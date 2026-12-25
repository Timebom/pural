import argparse
import logging
import sys

import assistant.stt as stt_menu
from assistant.audio import SAMPLE_RATE, chime, play
from assistant.config import ConfigError, load_settings
from assistant.controller import AssistantController, AssistantEvent
from assistant.speaker import Speaker
from assistant.tts import DEFAULT_ENGINE, ENGINES, create_tts, describe_engines


def _run_download_models(
    names: list[str],
    config_path: str | None = None,
    force: bool = False,
) -> None:
    from assistant.downloader import main as download_main

    argv: list[str] = []
    if config_path is not None:
        argv.extend(["--config", config_path])
    if force:
        argv.append("--force")

    lowered = [n.lower() for n in names]
    if "list" in lowered:
        argv.append("--list")
    elif "all" in lowered:
        argv.append("--all")
    else:
        argv.extend(lowered)
    download_main(argv)


def main() -> None:
    parser = argparse.ArgumentParser(prog="assistant")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--voice", action="store_true", help="push-to-talk")
    mode.add_argument("--wake", action="store_true", help="always listening")
    mode.add_argument("--status", action="store_true", help="check tools, models, audio, and LLM status")
    mode.add_argument("--ui", action="store_true", help="start localhost API & Web UI server")
    mode.add_argument(
        "--download-models",
        nargs="*",
        default=None,
        metavar="MODEL",
        help="download offline models (default: vad piper wake; or pass names, 'all', or 'list')",
    )
    parser.add_argument("--force", action="store_true", help="re-download models even if already cached")
    parser.add_argument("--config", help="path to a YAML settings file")
    parser.add_argument("--host", default="127.0.0.1", help="host to bind in --ui mode (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="port to bind in --ui mode (default: 8765)")
    parser.add_argument("--verbose", action="store_true", help="show timing logs")
    parser.add_argument("--tts", choices=list(ENGINES), help="speech engine for this run")
    parser.add_argument("--stt", choices=list(stt_menu.ENGINES), help="recognition engine for this run")
    parser.add_argument("--factory-defaults", action="store_true", help="ignore the engine chosen in the settings file")
    parser.add_argument("--list-engines", action="store_true", help="show the speech engines and quit")
    args = parser.parse_args()
    if args.factory_defaults and (args.tts or args.stt):
        parser.error("--factory-defaults cannot be combined with --tts or --stt")

    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(asctime)s %(name)s: %(message)s"
    )

    if args.download_models is not None:
        _run_download_models(args.download_models, config_path=args.config, force=args.force)
        return

    try:
        cfg = load_settings(args.config)
    except ConfigError as e:
        sys.exit(f"Could not load settings: {e}")

    if args.factory_defaults:
        tts_name, stt_name = DEFAULT_ENGINE, stt_menu.DEFAULT_ENGINE
    else:
        tts_name, stt_name = args.tts or cfg.tts.engine, args.stt or cfg.stt.engine
    effective_cfg = cfg.model_copy(
        update={
            "tts": cfg.tts.model_copy(update={"engine": tts_name}),
            "stt": cfg.stt.model_copy(update={"engine": stt_name}),
        }
    )

    if args.list_engines:
        print(describe_engines(tts_name))
        print(stt_menu.describe_engines(stt_name))
        return

    if args.status:
        from assistant.diagnostics import format_report, run_diagnostics
        results = run_diagnostics(effective_cfg, config_path=args.config)
        print(format_report(results))
        if any(r.status == "fail" for r in results):
            sys.exit(1)
        return

    if args.ui:
        from assistant.server import run_server
        run_server(effective_cfg, config_path=args.config, host=args.host, port=args.port)
        return

    resolved_cfg = effective_cfg.with_resolved_model_paths()
    try:
        tts = create_tts(resolved_cfg.tts, tts_name)
    except (ValueError, FileNotFoundError, ImportError, OSError, RuntimeError) as e:
        sys.exit(f"Could not start the '{tts_name}' speech engine: {e}")

    speaker = Speaker(tts)
    controller = AssistantController(cfg, speaker=speaker)

    def on_event(event: AssistantEvent) -> None:
        if event.kind == "assistant":
            print(f"assistant> {event.text}")
        elif event.kind == "announcement":
            print(f"\nassistant> {event.text}")

    controller.subscribe(on_event)

    if controller.llm_problem:
        print(f"LLM disabled: {controller.llm_problem}")

    voice_mode = args.voice or args.wake
    stt = None
    if voice_mode:  # heavy imports only when needed
        from assistant.runtime import listen_once, wake_turn
        from assistant.vad import SileroVAD
        from assistant.wakeword import WakeWordDetector
        device = cfg.audio.input_device
        record_opts = {
            "wait_seconds": cfg.vad.wait_seconds,
            "max_seconds": cfg.vad.max_seconds,
            "preroll_frames": cfg.vad.preroll_frames,
        }
        vad = SileroVAD(resolved_cfg.vad.path, threshold=resolved_cfg.vad.threshold)
        try:
            stt = stt_menu.create_stt(resolved_cfg.stt, stt_name)
        except (ValueError, FileNotFoundError, ImportError, OSError, RuntimeError) as e:
            controller.close()
            sys.exit(f"Could not start the '{stt_name}' speech recognition engine: {e}")
        if args.wake:
            detector = WakeWordDetector(cfg.wake.phrase, cfg.wake.threshold,
                cfg.wake.cooldown_seconds)
            print(f"Say '{cfg.wake.phrase.replace('_', ' ')}'. Ctrl+C to quit.")
        else:
            print("Press Enter to talk. Ctrl+C to quit.")
    else:
        print("Type a command (empty line to quit).")

    def get_command() -> str | None:
        """Next command. '' = heard nothing (keep going), None = quit."""
        if args.wake:
            with controller.recording():
                return wake_turn(
                    detector,
                    vad,
                    stt,
                    on_wake=lambda: play(chime(), SAMPLE_RATE),
                    device=device,
                    interrupt=controller.pending_announcements,
                    silence_seconds=cfg.vad.command_silence,
                    **record_opts,
                )
        if args.voice:
            input("[Enter to talk]")
            print("listening...")
            controller.set_state("listening")
            try:
                with controller.recording():
                    return listen_once(
                        vad,
                        stt,
                        device=device,
                        silence_seconds=cfg.vad.answer_silence,
                        **record_opts,
                    )
            finally:
                controller.set_state("idle")
        return input("you> ").strip() or None

    def get_answer() -> str:
        """Answer to a question we just asked: no wake word, more patient than a command."""
        if voice_mode:
            print("listening...")
            controller.set_state("listening")
            try:
                with controller.recording():
                    return listen_once(
                        vad,
                        stt,
                        device=device,
                        silence_seconds=cfg.vad.answer_silence,
                        **record_opts,
                    )
            finally:
                controller.set_state("idle")
        return input("you> ").strip()

    try:
        while True:
            try:
                controller.flush_announcements()
                text = get_command()
                if text is None:
                    break
                if not text:
                    if not controller.pending_announcements():  # interrupted by an announcement: stay quiet
                        print("(heard nothing)")
                    continue
                if voice_mode:
                    print("you>", text)
                reply = controller.handle_text(text)
                while reply.awaiting_answer:
                    answer = get_answer()
                    if not answer:
                        controller.cancel()
                        print("(heard nothing)")
                        break
                    if voice_mode:
                        print("you>", answer)
                    reply = controller.handle_text(answer)
            except (EOFError, KeyboardInterrupt):
                break
    finally:
        close_stt = getattr(stt, "close", None)
        if callable(close_stt):
            close_stt()
        for message in controller.close():
            print(f"\nassistant> {message}")


if __name__ == "__main__":
    main()
