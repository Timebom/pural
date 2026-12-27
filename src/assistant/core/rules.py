from assistant.core.intents import RuleEngine

_MACHINE = r"(?:laptop|computer|mac|macbook|pc|machine|system)"
_THE_MACHINE = rf"(?:the\s+|my\s+|this\s+)?{_MACHINE}"
_RESOURCE = r"(?:memory|ram|disk|storage|battery|cpu|processor)"
# Status questions only count when they are not "how do I ..." questions.
_STATUS = r"^(?!.*\bhow\s+(?:do|can|could|would|should|to)\b).*?"
_NO_TRIVIA = r"^(?!.*\b(?:what\s+(?:causes?|is\s+an?\b|are\s+(?!my\b))|why\s+(?:is|are|do|does)|how\s+(?:do|does|is)|explain|define|meaning\s+of)\b)"
_POLITE = r"^(?:(?:can|could|would|will)\s+you\s+)?"
_NUM_START = (
    r"(?:\d+|a|an|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
    r"fifteen|twenty|thirty|forty|fifty|sixty|half)"
)


def build_default_engine() -> RuleEngine:
    """Hardened rule engine. Order = priority: specific first, general later."""
    e = RuleEngine()

    # Reminders.
    e.add("delete_reminder", r"\b(?:delete|cancel|remove|clear)\s+(?P<task>all|every)\b.*\breminders?\b")
    e.add("delete_reminder", r"\b(?:delete|cancel|remove)\s+(?:my\s+|the\s+)?reminder\s+(?:about\s+|to\s+|for\s+)?(?P<task>.+)")
    e.add("delete_reminder", r"\b(?:delete|cancel|remove)\s+(?:my\s+|the\s+)?(?P<task>.+?)\s+reminders?\b")
    e.add("delete_reminder", r"\b(?:delete|cancel|remove|clear)\b.*\breminders?\b")
    e.add("list_reminders",
        _NO_TRIVIA + r".*\b(?:what(?:'s| are| is)\s+(?:my|the)\s+(?:next\s+)?reminders?"
        r"|do\s+i\s+have\s+(?:any\s+)?reminders?"
        r"|(?:list|show|read|check|view)\s+(?:my\s+|all\s+)?reminders?"
        r"|(?:my|next)\s+reminders?)\b")
    e.add("set_reminder", r"\b(?:set|add|create|make)\s+(?:a\s+|an\s+)?reminder\s+(?:to\s+|about\s+|for\s+|that\s+)?(?P<text>.+)")
    e.add("set_reminder", r"\bremind me\s+(?:to\s+|about\s+|that\s+)?(?P<text>.+)")
    e.add("set_reminder", r"\bdon'?t\s+let\s+me\s+forget\s+(?:to\s+|about\s+|that\s+)?(?P<text>.+)")
    e.add("set_reminder", r"\b(?:set|add|create|make)\s+(?:a\s+|an\s+)?reminder\b|\bremind me\b")

    # System status: battery, cpu, memory, disk, or a general check.
    # These fire only when the words clearly mean THIS computer.
    e.add("system_status",
        _STATUS + r"\bmy\s+(?:(?:free|available|disk|hard drive|laptop|computer|mac)(?:'s)?\s+)*"
        r"(?P<what>ram|disk|storage|battery|cpu|processor"
        r"|memory(?=\s+(?:usage|use|status|free|left|space|is\s+(?:full|free|low|used))))\b")
    e.add("system_status",
        _STATUS + rf"\b(?P<what>{_RESOURCE})\b.*\b(?:on|of|in|does|has|for)\s+(?:this|my)\s+{_MACHINE}\b")
    e.add("system_status",
        _STATUS + rf"\b(?:this|my)\s+{_MACHINE}(?:'s)?\s+(?:(?:free|available)\s+)?(?P<what>{_RESOURCE})\b")
    e.add("system_status",
        _STATUS + r"\bhow much\s+(?:(?:free|available|disk)\s+)*(?P<what>memory|ram|disk|storage|battery)"
        r"(?:\s+space)?\s+(?:do i have|do we have|have i got|am i using|is\s+(?:free|left|available|used|remaining))\b")
    e.add("system_status",
        _STATUS + r"\b(?P<what>battery)\s+(?:level|percentage|percent|charge|status)\b"
        r"(?!\s+(?:of|for|in|on)\b)")
    e.add("system_status",
        _STATUS + rf"(?:\b{_MACHINE}\s+(?:status|stats|health)\b"
        rf"|\bhow(?:'s| is)\s+(?:my|this)\s+{_MACHINE}\b)")

    # Dictionary: explicit word definitions (above web_search so "look up X in the dictionary" wins).
    e.add("define_word", _POLITE + r"(?:define|dictionary)\s+(?:a\s+word\s*)?$")
    e.add("define_word", _POLITE + r"(?:define|dictionary)\s+(?:the\s+word\s+)?(?P<word>[a-z][a-z'-]*)\s*$")
    e.add("define_word",
        _POLITE + r"(?:what(?:'s| is)\s+)?(?:the\s+)?(?:definition|meaning)\s+of\s+(?:the\s+word\s+)?(?P<word>[a-z][a-z'-]*)\s*$")
    e.add("define_word",
        r"^what\s+does\s+(?:the\s+word\s+)?(?P<word>[a-z][a-z'-]*)\s+mean\s*$")
    e.add("define_word",
        _POLITE + r"look\s+up\s+(?:the\s+word\s+)?(?P<word>[a-z][a-z'-]*)\s+in\s+(?:the\s+)?dictionary\s*$")

    # Offline File Finder ("search my files ...") placed above web_search so it isn't swallowed by "search <query>".
    e.add("find_files",
        _POLITE + r"(?:find|locate|search)\s+(?:a\s+|an\s+|my\s+|the\s+)?(?:file|files|folder|folders|directory)\s*$")
    e.add("find_files",
        _POLITE + r"search\s+(?:my\s+|local\s+)?(?:files|folders|computer|disk|documents|downloads|desktop)\s+(?:for\s+)?(?P<query>.+?)\s*$")

    # Web search: explicit commands anchored at sentence start so "how does google work" stays chat.
    e.add("web_search",
        _POLITE + r"(?:search|look up|google)\s+(?:(?:the\s+)?(?:web|internet|online)\s+)?(?:for\s+)?(?P<query>.+)")
    e.add("web_search",
        _POLITE + r"find\s+(?P<query>.+?)\s+(?:online|on\s+the\s+(?:web|internet))\s*$")
    e.add("web_search", _POLITE + r"(?:search|look up|google)(?:\s+(?:the\s+)?(?:web|internet|online))?\s*$")

    # Alarms. Order matters: cancel, then list, then set.
    e.add("cancel_alarm", r"\b(?:cancel|delete|remove|clear)\s+(?P<which>all)\b.*\balarms?\b")
    e.add("cancel_alarm", r"\b(?:cancel|delete|remove|clear)\s+(?:my\s+|the\s+)?alarms?\s+(?:for|at)\s+(?P<which>.+)")
    e.add("cancel_alarm", r"\b(?:cancel|delete|remove|clear)\s+(?:my\s+|the\s+)?(?:(?P<which>.+?)\s+)?alarms?\b")
    e.add("list_alarms",
        _NO_TRIVIA + r".*\b(?:what\s+alarms?\s+(?:do\s+i\s+have|are\s+(?:set|active))"
        r"|what(?:'s| are| is)\s+(?:my|the)\s+(?:next\s+)?alarms?"
        r"|which\s+alarms?\s+(?:are|do\s+i\s+have)"
        r"|do\s+i\s+have\s+(?:any\s+)?alarms?"
        r"|(?:list|show|check|view)\s+(?:my\s+|all\s+)?alarms?"
        r"|(?:my|active|next)\s+alarms?"
        r"|alarms?\s+(?:are\s+|is\s+)?set)\b")
    e.add("set_alarm", r"\b(?:set|add|create|make)\s+(?:an?\s+)?(?P<repeat>daily)\s+alarm\b"
        r"(?:\s+(?:for\s+|at\s+)?(?P<when>.+))?")
    e.add("set_alarm", r"\b(?:set|add|create|make)\s+(?:an?\s+)?alarm\s+(?:for\s+|at\s+)?(?P<when>.+)")
    e.add("set_alarm", r"\b(?:set|add|create|make)\s+(?:an?\s+)?alarm\b")
    e.add("set_alarm", r"\balarm\s+(?:for|at)\s+(?P<when>.+)")
    e.add("set_alarm", r"\bwake me(?: up)?\s+(?P<when>(?!up\b).+)")
    e.add("set_alarm", r"\bwake me\b")

    # Power. Deliberately narrow and whole-sentence: "shut down the server" must not match.
    e.add("shutdown", _POLITE + rf"(?:shut\s*down|power\s+(?:off|down))(?:\s+{_THE_MACHINE})?\s*$")
    e.add("shutdown", _POLITE + rf"(?:turn|switch)\s+off\s+{_THE_MACHINE}\s*$")
    e.add("shutdown", _POLITE + rf"(?:turn|switch)\s+{_THE_MACHINE}\s+off\s*$")
    e.add("suspend", _POLITE + rf"(?:suspend|hibernate)(?:\s+{_THE_MACHINE})?\s*$")
    e.add("suspend", _POLITE + rf"put\s+{_THE_MACHINE}\s+to\s+sleep\s*$")

    # Music control. Whole-sentence anchored so "play chess" or "skip breakfast" stay chat.
    _MEDIA = r"(?:(?:the|my|this)\s+)?(?:music|song|track|audio|playback)"
    e.add("next_track",
        _POLITE + r"(?:skip(?:\s+(?:this|the|to\s+the\s+next))?(?:\s+(?:song|track))?"
        r"|(?:play\s+)?(?:the\s+)?next\s+(?:song|track))\s*$")
    e.add("previous_track",
        _POLITE + r"(?:(?:play\s+)?(?:the\s+)?(?:previous|last)\s+(?:song|track)"
        r"|go\s+back\s+(?:a\s+)?(?:song|track))\s*$")
    e.add("pause_music",
        _POLITE + rf"(?:pause(?:\s+{_MEDIA})?|(?:stop|turn\s+off)\s+{_MEDIA}|stop\s+playing)\s*$")
    e.add("play_music",
        _POLITE + rf"(?:(?:play|resume|unpause)(?:\s+{_MEDIA})?"
        rf"|(?:start|continue)\s+{_MEDIA}|continue\s+playing)\s*$")
    e.add("now_playing",
        r"^(?:what(?:'s| is)\s+(?:currently\s+)?playing(?:\s+(?:right\s+)?now)?"
        r"|what\s+(?:song|track|music)\s+is\s+(?:this|playing)(?:\s+(?:right\s+)?now)?"
        r"|who(?:'s| is)\s+(?:singing|playing)(?:\s+this)?|who\s+sings\s+this|now\s+playing)\s*$")

    # Calendar view: personal schedule/events only, never historical trivia.
    _CAL_WHEN = (
        r"(?:this|next)\s+week|today|tomorrow"
        r"|(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)"
        r"|(?:january|february|march|april|may|june|july|august|september|october|november|december)\s+\d{1,2}"
    )
    _CAL_CONTEXT = (
        r"(?:(?:what(?:'s| is)\s+on\s+)?(?:my|the)\s+(?:calendar|schedule|agenda)"
        r"|(?:check|show|read|view|list)\s+(?:my\s+)?(?:calendar|schedule|agenda|events|meetings|appointments)"
        r"|(?:my|upcoming)\s+(?:events|meetings|appointments)"
        r"|do\s+i\s+have\s+(?:any\s+)?(?:events|meetings|appointments|anything\s+on\s+my\s+(?:calendar|schedule)))"
    )
    e.add("get_calendar",
        r"\b(?:what(?:'s| is)|when(?:'s| is))\s+(?:my\s+|the\s+)?(?P<when>next)\s+"
        r"(?:calendar\s+)?(?:event|meeting|appointment)\b")
    e.add("get_calendar",
        rf"\b{_CAL_CONTEXT}\b.*?\b(?:for|on)?\s*(?P<when>{_CAL_WHEN})\b")
    e.add("get_calendar",
        r"\b(?P<when>today|tomorrow|monday|tuesday|wednesday|thursday|friday|saturday|sunday)(?:'s)?\s+"
        r"(?:calendar|schedule|agenda|events|meetings|appointments)\b")
    e.add("get_calendar",
        rf"\b(?:am\s+i\s+(?:busy|free)|do\s+i\s+have\s+(?:any\s+)?plans|what\s+do\s+i\s+have)\s+(?:for\s+|on\s+)?(?P<when>{_CAL_WHEN})\b")
    e.add("get_calendar", rf"\b{_CAL_CONTEXT}\b")

    # Weather: skip trivia ("what causes bad weather") while catching natural weather queries.
    e.add("get_weather",
        _NO_TRIVIA + r".*\b(?:weather|forecast|temperature)\b.*?\b(?:in|at|for)\s+(?P<location>.+)")
    e.add("get_weather",
        _NO_TRIVIA + r".*\b(?:weather|forecast|temperature|rain|snow)\b.*?\b(?P<day>tomorrow)\b")
    e.add("get_weather",
        _NO_TRIVIA + r".*\b(?P<day>tomorrow)'s\s+(?:weather|forecast)\b")
    e.add("get_weather",
        _NO_TRIVIA + r".*(?:\b(?:what(?:'s| is)|how(?:'s| is)|check)\s+(?:the\s+)?(?:weather|forecast|temperature)\b"
        r"|\b(?:is\s+it\s+(?:going\s+to\s+|gonna\s+)?(?:rain|snow|raining|snowing|sunny|cloudy|hot|cold|warm)|will\s+it\s+(?:rain|snow)|do\s+i\s+need\s+an?\s+umbrella)\b"
        r"|^(?:weather|forecast)(?:\s+(?:today|now|like))?\s*$)")

    # Get Time or Date
    e.add("get_time",
        r"\bwhat(?:'s| is)?\s+the\s+time\b|\bwhat\s+time\s+is\s+it\b"
        r"|\btell me the time\b|\bcurrent time\b|\b(?:got|have)\s+the\s+time\b"
        r"|\btime\s+right\s+now\b|^time\s*$")
    e.add("get_date",
        r"\bwhat(?:'s| is)?\s+(?:the\s+|today's\s+)?date\b"
        r"|\bwhat\s+day\s+(?:of\s+the\s+week\s+)?is\s+(?:it|today)\b"
        r"|\bwhat\s+(?:month|year)\s+is\s+(?:it|this)\b"
        r"|\btoday's date\b|\bwhat(?:'s| is)\s+today\s*$")

    # Timers. Order matters: cancel, then list, then set.
    e.add("cancel_timer", r"\b(?:cancel|delete|remove|clear|stop)\s+(?P<which>all|every)\b.*\btimers?\b")
    e.add("cancel_timer", r"\b(?:cancel|delete|remove|stop)\s+(?:my\s+|the\s+)?timers?\s+(?:for\s+)?(?P<which>.+)")
    e.add("cancel_timer", r"\b(?:cancel|delete|remove|stop)\s+(?:my\s+|the\s+)?(?:(?P<which>.+?)\s+)?timers?\b")
    e.add("list_timers",
        _NO_TRIVIA + r".*\b(?:how\s+much\s+time(?:'s|\s+is)?\s+left(?:\s+on\s+(?:my|the)\s+timer)?"
        r"|time\s+left\s+on\s+(?:my|the)\s+timer"
        r"|what\s+timers?\s+(?:are|do\s+i\s+have)"
        r"|which\s+timers?\s+(?:are|do\s+i\s+have)"
        r"|do\s+i\s+have\s+(?:any\s+)?timers?"
        r"|(?:list|show|check)\s+(?:my\s+|active\s+)?timers?"
        r"|(?:my|active)\s+timers?)\b")
    e.add("set_timer", rf"\b(?:timer|countdown)\s+(?:for\s+)?(?P<duration>{_NUM_START}\b.+)")
    e.add("set_timer", r"\b(?:set|start)\s+(?:a|an)\s+(?P<duration>.+?)\s+(?:timer|countdown)\b")
    e.add("set_timer", rf"^(?P<duration>{_NUM_START}\b.+?)\s+(?:timer|countdown)\s*$")
    e.add("set_timer", r"\b(?:set|start)\s+(?:(?:a|an)\s+)?(?:timer|countdown)\b")

    # Volume Control & Mute
    e.add("mute_volume", _POLITE + r"(?:mute|silence)(?:\s+(?:the\s+)?(?:volume|sound|audio|speakers?))?\s*$")
    e.add("mute_volume", _POLITE + r"(?P<action>unmute)(?:\s+(?:the\s+)?(?:volume|sound|audio|speakers?))?\s*$")
    e.add("set_volume", r"\bvolume\s+(?:to|at|on)\s+(?P<level>.+)")
    e.add("set_volume",
        r"^(?:set\s+)?(?:the\s+)?volume\s+(?P<level>(?:\d+|zero|ten|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred)\b.*)$")
    e.add("set_volume", r"\b(?:set|change)\s+(?:the\s+)?volume\b")
    e.add("volume_up",
        r"\bvolume up\b|\bturn (?:it |the volume )?up\b|\b(?:increase|raise) (?:the )?volume\b"
        r"|\blouder\b|\btoo\s+(?:quiet|soft)\b|\bcan't\s+hear\b")
    e.add("volume_down",
        r"\bvolume down\b|\bturn (?:it |the volume )?down\b"
        r"|\b(?:decrease|lower|reduce) (?:the )?volume\b|\bquieter\b|\bsofter\b|\btoo\s+loud\b")

    # Math Solve (prefixed or bare arithmetic expression with digits + operator)
    e.add("calculate",
        r"\b(?:what(?:'s| is)|calculate|compute|how much is)\s+"
        r"(?P<expression>(?=.*\d)(?=.*(?:\d\s*[-+*/^%x]\s*\d|\b(?:plus|minus|times|divided by"
        r"|multiplied by|over|to the power of|squared|percent)\b)).*)")
    e.add("calculate",
        r"^(?P<expression>-?\d[\d.,]*\s*(?:[-+*/^%x]|plus|minus|times|divided by|multiplied by|over|to the power of)\s*-?\d.*)$")

    # Jokes: require a request verb or bare "joke", never "what is a knock knock joke"
    e.add("tell_joke",
        _NO_TRIVIA + r".*(?:\b(?:tell|give|say|share|crack|got|know)\b.*\b(?:jokes?|puns?)\b"
        r"|\bmake me laugh\b|\bsay something funny\b|^(?:a\s+)?jokes?\s*$)")

    # Clipboard Assistant (native OS clipboard — placed before Quick Notes so "save clipboard as a note" wins).
    e.add("clear_clipboard",
        _POLITE + r"(?:clear|empty|wipe|erase)\s+(?:my\s+|the\s+)?clipboard\s*$")
    e.add("copy_text",
        _POLITE + r"(?:copy|put)\s+(?:this\s+)?(?P<text>.+?)\s+(?:to|into|on|onto)\s+(?:my\s+|the\s+)?clipboard\s*$")
    e.add("copy_text",
        _POLITE + r"copy\s+(?:to\s+(?:my\s+|the\s+)?clipboard\s+|this\s+)(?P<text>.+?)\s*$")
    e.add("copy_text",
        _POLITE + r"copy\s+(?:to\s+)?(?:my\s+|the\s+)?clipboard\s*$")
    e.add("clipboard_action",
        _POLITE + r"(?P<action>save|add|turn|convert)\s+(?:my\s+|the\s+)?clipboard\s+(?:as\s+|to\s+|into\s+)?(?:a\s+)?notes?\s*$")
    e.add("clipboard_action",
        _POLITE + r"(?P<action>translate\s+(?:my\s+|the\s+)?clipboard(?:\s+(?:text|content|contents))?\s+(?:to|into)\s+.+?)\s*$")
    e.add("clipboard_action",
        _POLITE + r"(?P<action>summarize|summarise|explain|rewrite|rephrase|polish|improve|proofread|fix\s+grammar(?:\s+in|\s+of)?|fix|bullet\s+points?|key\s+points?)\s+(?:of\s+|for\s+|from\s+)?(?:my\s+|the\s+)?clipboard(?:\s+(?:text|content|contents))?\s*$")
    e.add("clipboard_action",
        _POLITE + r"turn\s+(?:my\s+|the\s+)?clipboard(?:\s+(?:text|content))?\s+into\s+(?P<action>bullet\s+points?|a\s+summary|a\s+note|notes?)\s*$")
    e.add("read_clipboard",
        _POLITE + r"(?:what(?:'s| is)\s+(?:on|in)\s+(?:my\s+|the\s+)?clipboard"
        r"|what\s+did\s+i\s+(?:just\s+)?copy"
        r"|(?:read|show|check|view|get|paste)\s+(?:me\s+)?(?:my\s+|the\s+)?clipboard(?:\s+(?:text|content|contents))?)\s*$")

    # Quick Notes: explicit note commands (placed before generic open_app so "write a note" wins).
    e.add("delete_note",
        _POLITE + r"(?:delete|remove|clear|erase)\s+(?:my\s+|the\s+)?(?P<query>all|every|everything|last|latest|recent)\s+notes?\s*$")
    e.add("delete_note",
        _POLITE + r"(?:delete|remove|clear|erase)\s+(?:my\s+|the\s+|a\s+)?notes?(?:\s+(?:about|for|titled|named|saying))?\s*(?P<query>.*?)\s*$")
    e.add("list_notes",
        _POLITE + r"(?:list|show|read|check|get|see)\s+(?:me\s+)?(?:all\s+)?(?:my\s+|the\s+)?(?:saved\s+|quick\s+)?notes?\s*$")
    e.add("list_notes",
        r"^(?:what(?:'s| are)|do i have)\s+(?:any\s+)?(?:my\s+)?(?:saved\s+)?notes?\??\s*$")
    e.add("take_note",
        _POLITE + r"(?:take|save|write|make|add|create|jot\s+down|record)\s+(?:a\s+)?(?:quick\s+)?note(?:\s+(?:saying|that|about|for|:))?\s*(?P<text>.*?)\s*$")
    e.add("take_note",
        _POLITE + r"note\s+(?:down|this)(?:\s+(?:that|:))?\s*(?P<text>.*?)\s*$")

    # Offline File & Folder Finder (Spotlight-style — placed before open_app so "open downloads" wins).
    e.add("find_files",
        _POLITE + r"(?:find|locate)\s+(?:the\s+|my\s+|a\s+|an\s+)?(?:file|files|document|documents)\s+(?:named\s+|called\s+|for\s+)?(?P<query>.+?)\s*$")
    e.add("find_files",
        _POLITE + r"(?:find|locate)\s+(?:the\s+|my\s+|a\s+|an\s+)?(?P<query>.+?\b(?:folder|folders|directory|pdf|docx?|xlsx?|csv|pptx?|png|jpe?g|webp|mp4|mp3|wav|zip|txt|md|json|yaml|py|ics)\b.*?)\s*$")
    e.add("find_files",
        _POLITE + r"where\s+(?:is|are)\s+(?:the\s+|my\s+)?(?P<query>.+?\b(?:file|files|folder|directory|pdf|docx?|xlsx?|csv|pptx?|png|jpe?g|zip|txt|md)\b.*?)\??\s*$")
    e.add("open_folder",
        _POLITE + r"(?:open|show)\s+(?:the\s+|my\s+)?(?P<folder>downloads?|documents?|docs|desktop|pictures|photos|images|music|videos|movies|home)(?:\s+(?:folder|directory))?\s*$")
    e.add("open_folder",
        _POLITE + r"(?:open|show)\s+(?:the\s+|my\s+)?(?P<folder>.+?)\s+(?:folder|directory)\s*$")

    # Open apps: explicit verb-first commands, placed after specific tools so "start a timer" wins.
    e.add("open_app", _POLITE + r"(?:open|launch)\s+(?:an?\s+)?(?:app|application|program)\s*$")
    e.add("open_app", _POLITE + r"(?:open|launch|start)\s+(?:the\s+|my\s+)?(?P<app>.+?)\s*$")
    return e
