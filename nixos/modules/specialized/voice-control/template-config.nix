{
  enable = false;
  language = "de";
  endpoint = null;
  apiKeyFile = null;
  apiHeaderName = null;

  stt = {
    model = "stt";
    path = "/audio/transcriptions";
    timeout = 30;
  };

  tts = {
    model = "tts";
    voice = "de_DE-kerstin-low";
    path = "/audio/speech";
    responseFormat = null;
    playback = "pw-play";
  };

  wakeWord = {
    engine = "ptt";
    model = "hey_jarvis";
    modelFile = null;
    sensitivity = 0.5;
  };

  vad = {
    aggressiveness = 2;
    silenceMs = 800;
    maxSeconds = 15;
  };

  actions = [ ];

  extraPackages = [ ];
}