/**
 * ArenaX P4 - Modern Multiplayer Game Arena & WeChat Grade Communication Portal
 * High-performance WebSocket connection bridging to TCP game server.
 * Full-featured WeChat client: World/Group/Private chat, Voice recording,
 * Speech-to-Text (STT), Emojis, Image sharing, Quoted replies, and Message recall.
 */

class GameArenaApp {
  constructor() {
    this.ws = null;
    this.isConnected = false;
    this.username = localStorage.getItem("arenax_username") || "";
    this.avatar = localStorage.getItem("arenax_avatar") || "🦊";
    this.currentPassword = sessionStorage.getItem("arenax_password") || localStorage.getItem("arenax_password") || "";
    this.hasLoggedIn = !!localStorage.getItem("arenax_has_logged_in") && !!this.username;
    this.role = localStorage.getItem("arenax_role") || "player";
    this.token = localStorage.getItem("arenax_token") || "";
    this.currentRoom = null;
    this.soundEnabled = true;
    this.myScore = 0;

    // Account Authentication & Cloudflare Turnstile
    this.authMode = "login"; // "login" | "register"
    this.cfToken = null;
    this.turnstileWidgetId = null;
    this.turnstileSitekey = "1x00000000000000000000AA";
    this.turnstileEnabled = true;

    // View Mode: "chat" (WeChat focus), "split" (dual view), "arena" (quiz focus)
    this.currentViewMode = localStorage.getItem("arenax_view_mode") || "arena";

    // WeChat Conversation Management
    // activeConv: { type: "world" | "room" | "private", id: string, name: string, targetUser?: string }
    this.activeConv = { type: "world", id: "world", name: "世界频道 (全服广播)" };
    this.convMessages = {
      world: [],
      room: []
    };
    this.convUnread = {
      world: 0,
      room: 0
    };
    this.replyingTo = null; // Quoted message object
    this.onlineUsers = [];

    // Voice & Audio State
    this.audioCtx = null;
    this.mediaRecorder = null;
    this.recordedChunks = [];
    this.recordTimer = null;
    this.recordDurationSec = 0;
    this.isRecording = false;
    this.voiceMode = false; // false: text input, true: hold to speak button

    // Web Speech API (STT)
    this.speechRecognizer = null;
    this.isSpeechRecognizing = false;

    // Typing Status Throttle
    this.lastTypingSentTime = 0;
    this.typingHideTimer = null;

    // Game & Timer State
    this.activeQuestion = null;
    this.buzzWinner = null;
    this.timerInterval = null;
    this.timerTotalSec = 15;
    this.timerRemainSec = 0;

    // Latency Ping
    this.pingStartTime = 0;
    this.pingInterval = null;
    this.rttMs = 0;

    // In-situ Admin Privileges & Moderation Context
    this.adminToken = localStorage.getItem("arenax_admin_token") || sessionStorage.getItem("arenax_admin_token") || "";
    this.ctxTargetUser = null;
    this.ctxTargetRole = "player";

    // Discord Voice Channel (WebRTC Real-time Voice Chat)
    this.voiceConnected = false;
    this.voiceRoomId = null;
    this.voiceState = {
      isMuted: false,
      isDeafened: false,
      isSpeaking: false
    };
    this.voiceLocalStream = null;
    this.voiceAudioCtx = null;
    this.voiceLocalAnalyser = null;
    this.voicePeerConnections = new Map(); // username -> RTCPeerConnection
    this.voiceRemoteAudioElements = new Map(); // username -> HTMLAudioElement
    this.voiceParticipants = new Set(); // Set of usernames in voice
    this.voiceStates = new Map(); // username -> { is_speaking, is_muted, is_deafened }
    this.voiceConfig = {
      inputGain: 1.0,
      outputVol: 1.0,
      echoCancellation: true,
      noiseSuppression: true,
      autoGainControl: true,
      playSounds: true
    };
    this.voiceRtcConfig = {
      iceServers: [
        { urls: "stun:stun.l.google.com:19302" },
        { urls: "stun:stun1.l.google.com:19302" }
      ]
    };
    this.voiceVadInterval = null;
    this.voiceMeterInterval = null;
    this.lastVoiceRtt = 12;

    // Profile & Social State
    this.profileCache = {}; // username -> profile
    this.friendsData = { friends: [], pending_requests: [], blacklist: [] };
    this.notifications = [];
    this.activeProfileUsername = null;
    this.pendingInviteRoomId = null;
    this.targetAddFriendUser = null;
    this.targetRemarkUser = null;
    this.editSelectedAvatar = this.avatar;
    this.editSelectedTheme = "neon";
    this.editSelectedBanner = "gradient-1";
    this.editSelectedTags = [];

    this.initAudio();
    this.initSpeechRecognition();
    this.initElements();
    this.bindEvents();
    this.applyViewMode(this.currentViewMode);

    // 独立竞技场：未登录强制转至统一身份认证中心
    if (!this.hasLoggedIn) {
      window.location.replace("/?mode=login&redirect=/arena");
      return;
    } else {
      this.updateProfileUI();
      this.connect();
    }
  }

  // ---------------- Web Audio API Synthesizer ----------------
  initAudio() {
    try {
      const AudioContext = window.AudioContext || window.webkitAudioContext;
      this.audioCtx = new AudioContext();
    } catch (e) {
      console.warn("Web Audio not supported in browser", e);
    }
  }

  playTone(freq, type, duration, gainVal = 0.1) {
    if (!this.soundEnabled || !this.audioCtx) return;
    try {
      if (this.audioCtx.state === "suspended") this.audioCtx.resume();
      const osc = this.audioCtx.createOscillator();
      const gain = this.audioCtx.createGain();
      osc.type = type;
      osc.frequency.setValueAtTime(freq, this.audioCtx.currentTime);
      gain.gain.setValueAtTime(gainVal, this.audioCtx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.001, this.audioCtx.currentTime + duration);
      osc.connect(gain);
      gain.connect(this.audioCtx.destination);
      osc.start();
      osc.stop(this.audioCtx.currentTime + duration);
    } catch (e) {}
  }

  playBuzzSound() {
    this.playTone(220, "sawtooth", 0.25, 0.2);
    setTimeout(() => this.playTone(330, "sawtooth", 0.35, 0.25), 80);
  }

  playSuccessSound() {
    this.playTone(523.25, "sine", 0.15, 0.15); // C5
    setTimeout(() => this.playTone(659.25, "sine", 0.15, 0.15), 100); // E5
    setTimeout(() => this.playTone(783.99, "sine", 0.3, 0.18), 200); // G5
  }

  playErrorSound() {
    this.playTone(260, "triangle", 0.2, 0.2);
    setTimeout(() => this.playTone(196, "triangle", 0.3, 0.2), 150);
  }

  playChatSound() {
    this.playTone(880, "sine", 0.08, 0.05);
  }

  // ---------------- Web Speech API (Speech to Text) ----------------
  initSpeechRecognition() {
    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (SpeechRecognition) {
      this.speechRecognizer = new SpeechRecognition();
      this.speechRecognizer.lang = "zh-CN";
      this.speechRecognizer.continuous = false;
      this.speechRecognizer.interimResults = true;

      this.speechRecognizer.onstart = () => {
        this.isSpeechRecognizing = true;
        this.btnSpeechToText.classList.add("active");
        this.btnSpeechToText.textContent = "🛑 正在倾听...";
        this.showToast("正在倾听您的语音并实时转写中文...", "info");
      };

      this.speechRecognizer.onresult = (event) => {
        let transcript = "";
        for (let i = event.resultIndex; i < event.results.length; ++i) {
          transcript += event.results[i][0].transcript;
        }
        if (transcript) {
          this.chatInput.value = transcript;
          this.chatInput.focus();
        }
      };

      this.speechRecognizer.onerror = (event) => {
        console.warn("Speech recognition error:", event.error);
        this.stopSpeechRecognition();
        this.showToast(`语音识别提示: ${event.error}`, "warning");
      };

      this.speechRecognizer.onend = () => {
        this.stopSpeechRecognition();
      };
    }
  }

  toggleSpeechRecognition() {
    if (!this.speechRecognizer) {
      this.showToast("当前浏览器未开放 Web Speech API 接口，建议使用 Chrome/Edge 浏览器", "warning");
      return;
    }
    if (this.isSpeechRecognizing) {
      this.speechRecognizer.stop();
      this.stopSpeechRecognition();
    } else {
      try {
        this.speechRecognizer.start();
      } catch (e) {
        console.warn("Cannot start speech recognition", e);
      }
    }
  }

  stopSpeechRecognition() {
    this.isSpeechRecognizing = false;
    if (this.btnSpeechToText) {
      this.btnSpeechToText.classList.remove("active");
      this.btnSpeechToText.textContent = "🗣️ 语音转文字";
    }
  }

  // ---------------- DOM Element Binding ----------------
  initElements() {
    // Header & Status
    this.connStatusText = document.getElementById("connStatusText");
    this.pulseDot = document.getElementById("pulseDot");
    this.latencyBadge = document.getElementById("latencyBadge");
    this.sessionTokenVal = document.getElementById("sessionTokenVal");
    this.btnSimDrop = document.getElementById("btnSimDrop");
    this.btnResumeSess = document.getElementById("btnResumeSess");
    this.currentAvatar = document.getElementById("currentAvatar");
    this.currentUsername = document.getElementById("currentUsername");
    this.currentRoleBadge = document.getElementById("currentRoleBadge");
    this.btnSoundToggle = document.getElementById("btnSoundToggle");

    // Metrics
    this.statOnlineUsers = document.getElementById("statOnlineUsers");
    this.statRoomsCount = document.getElementById("statRoomsCount");
    this.statCurrentChannel = document.getElementById("statCurrentChannel");
    this.statMyScore = document.getElementById("statMyScore");
    this.statPingRtt = document.getElementById("statPingRtt");

    // Mode Bar
    this.mainWorkspace = document.getElementById("mainWorkspace");
    this.btnModeChat = document.getElementById("btnModeChat");
    this.btnModeSplit = document.getElementById("btnModeSplit");
    this.btnModeArena = document.getElementById("btnModeArena");
    this.lblModeStatus = document.getElementById("lblModeStatus");
    this.wechatGlobalUnread = document.getElementById("wechatGlobalUnread");
    this.btnToggleSplitSidebars = document.getElementById("btnToggleSplitSidebars");
    this.lblSplitSidebarToggle = document.getElementById("lblSplitSidebarToggle");

    // Left Panel (Lobby)
    this.roomListContainer = document.getElementById("roomListContainer");
    this.userListContainer = document.getElementById("userListContainer");
    this.onlineBadge = document.getElementById("onlineBadge");
    this.btnOpenCreateRoom = document.getElementById("btnOpenCreateRoom");
    this.btnRefreshLobby = document.getElementById("btnRefreshLobby");
    this.inputQuickRoomId = document.getElementById("inputQuickRoomId");
    this.btnQuickJoinRoom = document.getElementById("btnQuickJoinRoom");
    this.btnSpawnBots = document.getElementById("btnSpawnBots");
    this.btnStopBots = document.getElementById("btnStopBots");
    this.botCountSelect = document.getElementById("botCountSelect");
    this.botModeSelect = document.getElementById("botModeSelect");

    // Arena Center
    this.arenaStage = document.getElementById("arenaStage");
    this.arenaRoomBadge = document.getElementById("arenaRoomBadge");
    this.btnCopyRoomId = document.getElementById("btnCopyRoomId");
    this.arenaRoomTitle = document.getElementById("arenaRoomTitle");
    this.btnStartGame = document.getElementById("btnStartGame");
    this.btnLeaveRoom = document.getElementById("btnLeaveRoom");
    this.lblRoundPill = document.getElementById("lblRoundPill");
    this.lblCategoryPill = document.getElementById("lblCategoryPill");
    this.lblTimerCount = document.getElementById("lblTimerCount");
    this.lblQuestionText = document.getElementById("lblQuestionText");
    this.timerProgressCircle = document.getElementById("timerProgressCircle");
    this.timerInnerVal = document.getElementById("timerInnerVal");
    this.btnGiantBuzz = document.getElementById("btnGiantBuzz");
    this.buzzSubText = document.getElementById("buzzSubText");
    this.buzzLockBanner = document.getElementById("buzzLockBanner");
    this.buzzLockText = document.getElementById("buzzLockText");
    this.optionBtns = document.querySelectorAll(".option-btn");

    // WeChat Portal & Sidebar
    this.wechatPortal = document.getElementById("wechatPortal");
    this.wechatSearchInput = document.getElementById("wechatSearchInput");
    this.sessionItemWorld = document.getElementById("sessionItemWorld");
    this.sessionItemRoom = document.getElementById("sessionItemRoom");
    this.roomSessionTitle = document.getElementById("roomSessionTitle");
    this.roomLastMsg = document.getElementById("roomLastMsg");
    this.roomLastTime = document.getElementById("roomLastTime");
    this.roomUnreadBadge = document.getElementById("roomUnreadBadge");
    this.worldLastMsg = document.getElementById("worldLastMsg");
    this.worldLastTime = document.getElementById("worldLastTime");
    this.worldUnreadBadge = document.getElementById("worldUnreadBadge");
    this.wechatOnlineCount = document.getElementById("wechatOnlineCount");
    this.wechatContactsList = document.getElementById("wechatContactsList");

    // WeChat Main View
    this.activeChatAvatar = document.getElementById("activeChatAvatar");
    this.activeChatTitle = document.getElementById("activeChatTitle");
    this.activeChatSubtitle = document.getElementById("activeChatSubtitle");
    this.typingIndicator = document.getElementById("typingIndicator");
    this.chatScroll = document.getElementById("chatScroll");
    this.btnClearChat = document.getElementById("btnClearChat");

    // WeChat Quote Bar
    this.wechatQuoteBar = document.getElementById("wechatQuoteBar");
    this.quoteSenderLabel = document.getElementById("quoteSenderLabel");
    this.quoteTextLabel = document.getElementById("quoteTextLabel");
    this.btnCancelQuote = document.getElementById("btnCancelQuote");

    // WeChat Toolbar & Inputs
    this.btnToggleVoiceMode = document.getElementById("btnToggleVoiceMode");
    this.btnSpeechToText = document.getElementById("btnSpeechToText");
    this.btnEmojiToggle = document.getElementById("btnEmojiToggle");
    this.wechatEmojiPanel = document.getElementById("wechatEmojiPanel");
    this.emojiGrid = document.getElementById("emojiGrid");
    this.btnCloseEmoji = document.getElementById("btnCloseEmoji");
    this.imageFileInput = document.getElementById("imageFileInput");
    this.inputTextContainer = document.getElementById("inputTextContainer");
    this.inputVoiceContainer = document.getElementById("inputVoiceContainer");
    this.btnHoldToTalk = document.getElementById("btnHoldToTalk");
    this.chatInput = document.getElementById("chatInput");
    this.btnSendChat = document.getElementById("btnSendChat");

    // Modals
    this.modalImageLightbox = document.getElementById("modalImageLightbox");
    this.lightboxImg = document.getElementById("lightboxImg");
    this.btnCloseLightbox = document.getElementById("btnCloseLightbox");

    this.voiceRecordingOverlay = document.getElementById("voiceRecordingOverlay");
    this.recordingTimeDisplay = document.getElementById("recordingTimeDisplay");
    this.recordingTip = document.getElementById("recordingTip");
    this.btnCancelRecording = document.getElementById("btnCancelRecording");
    this.btnFinishRecording = document.getElementById("btnFinishRecording");

    this.leaderboardContainer = document.getElementById("leaderboardContainer");
    this.replayContainer = document.getElementById("replayContainer");
    this.btnFetchReplay = document.getElementById("btnFetchReplay");

    this.modalCreateRoom = document.getElementById("modalCreateRoom");
    this.btnCloseCreateRoom = document.getElementById("btnCloseCreateRoom");
    this.btnCancelCreateRoom = document.getElementById("btnCancelCreateRoom");
    this.btnSubmitCreateRoom = document.getElementById("btnSubmitCreateRoom");
    this.inputNewRoomName = document.getElementById("inputNewRoomName");
    this.inputNewRoomId = document.getElementById("inputNewRoomId");
    this.selectMaxPlayers = document.getElementById("selectMaxPlayers");

    this.modalLogin = document.getElementById("modalLogin");
    this.authTabs = document.getElementById("authTabs");
    this.tabBtnLogin = document.getElementById("tabBtnLogin");
    this.tabBtnRegister = document.getElementById("tabBtnRegister");
    this.btnSwitchAuthMode = document.getElementById("btnSwitchAuthMode");
    this.authSwitchPrompt = document.getElementById("authSwitchPrompt");
    this.inputLoginUsername = document.getElementById("inputLoginUsername");
    this.inputLoginPassword = document.getElementById("inputLoginPassword");
    this.inputRegisterPasswordConfirm = document.getElementById("inputRegisterPasswordConfirm");
    this.groupConfirmPassword = document.getElementById("groupConfirmPassword");
    this.groupRegisterAvatar = document.getElementById("groupRegisterAvatar");
    this.groupRegisterRole = document.getElementById("groupRegisterRole");
    this.groupRegisterEmail = document.getElementById("groupRegisterEmail");
    this.inputRegisterEmail = document.getElementById("inputRegisterEmail");
    this.groupRegisterEmailCode = document.getElementById("groupRegisterEmailCode");
    this.inputRegisterEmailCode = document.getElementById("inputRegisterEmailCode");
    this.btnSendEmailCodeModal = document.getElementById("btnSendEmailCodeModal");
    this.lblModalEmailCodeTimer = document.getElementById("lblModalEmailCodeTimer");
    this.modalDevCodeHintBox = document.getElementById("modalDevCodeHintBox");
    this.modalDevCodeVal = document.getElementById("modalDevCodeVal");
    this.btnModalDevAutofill = document.getElementById("btnModalDevAutofill");
    this.modalEmailCooldownTimer = null;
    this.registerEmail = "";
    this.registerEmailCode = "";
    this.btnTogglePassword = document.getElementById("btnTogglePassword");
    this.btnToggleConfirmPassword = document.getElementById("btnToggleConfirmPassword");
    this.turnstileBox = document.getElementById("turnstileBox");
    this.turnstileStatusText = document.getElementById("turnstileStatusText");
    this.cfTurnstileWidget = document.getElementById("cfTurnstileWidget");
    this.btnSubmitLogin = document.getElementById("btnSubmitLogin");
    this.loginAlertBanner = document.getElementById("loginAlertBanner");
    this.selectedAvatarPreview = document.getElementById("selectedAvatarPreview");
    this.btnSwitchAccount = document.getElementById("btnSwitchAccount");

    // Admin Control Panel Elements
    this.btnOpenAdminPanel = document.getElementById("btnOpenAdminPanel");
    this.modalAdminPanel = document.getElementById("modalAdminPanel");
    this.btnCloseAdminPanel = document.getElementById("btnCloseAdminPanel");
    this.btnRefreshAdminData = document.getElementById("btnRefreshAdminData");
    this.adminTabBtns = document.querySelectorAll(".admin-tab-btn");
    this.adminTabPanes = document.querySelectorAll(".admin-tab-pane");

    // Admin Rooms & Mute
    this.adminRoomsTbody = document.getElementById("adminRoomsTbody");
    this.adminRoomsCountBadge = document.getElementById("adminRoomsCountBadge");
    this.adminMuteUsername = document.getElementById("adminMuteUsername");
    this.adminMuteDuration = document.getElementById("adminMuteDuration");
    this.btnAdminDoMute = document.getElementById("btnAdminDoMute");
    this.btnAdminDoUnmute = document.getElementById("btnAdminDoUnmute");
    this.adminMutedList = document.getElementById("adminMutedList");
    this.adminMutedCount = document.getElementById("adminMutedCount");

    // Admin Broadcast
    this.adminBroadcastContent = document.getElementById("adminBroadcastContent");
    this.btnAdminSendBroadcast = document.getElementById("btnAdminSendBroadcast");

    // Admin Censor
    this.adminCurrentModeBadge = document.getElementById("adminCurrentModeBadge");
    this.censorTotalChecked = document.getElementById("censorTotalChecked");
    this.censorViolationsDetected = document.getElementById("censorViolationsDetected");
    this.censorMaskedCount = document.getElementById("censorMaskedCount");
    this.censorBlockedCount = document.getElementById("censorBlockedCount");
    this.adminSandboxInput = document.getElementById("adminSandboxInput");
    this.btnAdminRunSandbox = document.getElementById("btnAdminRunSandbox");
    this.btnAdminClearSandbox = document.getElementById("btnAdminClearSandbox");
    this.sandboxResultBox = document.getElementById("sandboxResultBox");
    this.sandboxHitWords = document.getElementById("sandboxHitWords");
    this.sandboxHitCategories = document.getElementById("sandboxHitCategories");
    this.sandboxFilteredText = document.getElementById("sandboxFilteredText");
    this.sandboxLatency = document.getElementById("sandboxLatency");

    // Admin Lexicon
    this.adminWordCountChip = document.getElementById("adminWordCountChip");
    this.adminViolationCountChip = document.getElementById("adminViolationCountChip");
    this.lexiconChipsContainer = document.getElementById("lexiconChipsContainer");
    this.adminLexiconSearch = document.getElementById("adminLexiconSearch");
    this.adminNewWordInput = document.getElementById("adminNewWordInput");
    this.adminNewWordCat = document.getElementById("adminNewWordCat");
    this.btnAdminAddWord = document.getElementById("btnAdminAddWord");

    // Admin Audit Stream
    this.adminAuditTbody = document.getElementById("adminAuditTbody");
    this.btnAdminRefreshAudit = document.getElementById("btnAdminRefreshAudit");

    this.allLexiconWords = [];
    this.currentLexiconCat = "all";

    // In-situ Moderation & Context Menu Elements
    this.btnQuickModPanel = document.getElementById("btnQuickModPanel");
    this.btnSlashCmdsHelp = document.getElementById("btnSlashCmdsHelp");
    this.userContextMenu = document.getElementById("userContextMenu");
    this.ctxAvatar = document.getElementById("ctxAvatar");
    this.ctxUsername = document.getElementById("ctxUsername");
    this.ctxRole = document.getElementById("ctxRole");
    this.btnCloseContextMenu = document.getElementById("btnCloseContextMenu");
    this.ctxActionWhisper = document.getElementById("ctxActionWhisper");
    this.ctxActionMention = document.getElementById("ctxActionMention");
    this.ctxActionCopy = document.getElementById("ctxActionCopy");
    this.ctxActionKick = document.getElementById("ctxActionKick");

    // Quick Admin Popover Elements
    this.quickAdminPopover = document.getElementById("quickAdminPopover");
    this.btnCloseQuickAdmin = document.getElementById("btnCloseQuickAdmin");
    this.qadminAuthBadge = document.getElementById("qadminAuthBadge");
    this.qadminBroadcastInput = document.getElementById("qadminBroadcastInput");
    this.btnQadminSendBroadcast = document.getElementById("btnQadminSendBroadcast");
    this.qadminMuteUser = document.getElementById("qadminMuteUser");
    this.qadminMuteDuration = document.getElementById("qadminMuteDuration");
    this.btnQadminExecuteMute = document.getElementById("btnQadminExecuteMute");
    this.btnQadminExecuteUnmute = document.getElementById("btnQadminExecuteUnmute");
    this.qadminCurrentRoomLbl = document.getElementById("qadminCurrentRoomLbl");
    this.btnQadminDisbandRoom = document.getElementById("btnQadminDisbandRoom");
    this.btnQuickAuthToggle = document.getElementById("btnQuickAuthToggle");

    // Quick Admin Password Prompt Elements
    this.modalQuickAuth = document.getElementById("modalQuickAuth");
    this.btnCloseQuickAuth = document.getElementById("btnCloseQuickAuth");
    this.btnCancelQuickAuth = document.getElementById("btnCancelQuickAuth");
    this.btnSubmitQuickAuth = document.getElementById("btnSubmitQuickAuth");
    this.inputQuickAuthPassword = document.getElementById("inputQuickAuthPassword");
    this.quickAuthAlert = document.getElementById("quickAuthAlert");
    this.quickAuthPromptText = document.getElementById("quickAuthPromptText");

    // Discord Voice Channel Elements
    this.discordVoiceDock = document.getElementById("discordVoiceDock");
    this.voiceStatusIndicator = document.getElementById("voiceStatusIndicator");
    this.voiceConnDot = document.getElementById("voiceConnDot");
    this.voiceConnTitle = document.getElementById("voiceConnTitle");
    this.voiceConnDesc = document.getElementById("voiceConnDesc");
    this.voiceRttTag = document.getElementById("voiceRttTag");
    this.voiceRoomTarget = document.getElementById("voiceRoomTarget");
    this.voiceRoomNameText = document.getElementById("voiceRoomNameText");
    this.voiceMemberCountBadge = document.getElementById("voiceMemberCountBadge");
    this.btnJoinVoiceMain = document.getElementById("btnJoinVoiceMain");
    this.voiceActiveCtrls = document.getElementById("voiceActiveCtrls");
    this.btnVoiceMute = document.getElementById("btnVoiceMute");
    this.voiceMuteIcon = document.getElementById("voiceMuteIcon");
    this.btnVoiceDeafen = document.getElementById("btnVoiceDeafen");
    this.voiceDeafenIcon = document.getElementById("voiceDeafenIcon");
    this.btnVoiceSettings = document.getElementById("btnVoiceSettings");
    this.btnVoiceDisconnect = document.getElementById("btnVoiceDisconnect");

    // Discord Room Voice Grid
    this.discordVoiceStage = document.getElementById("discordVoiceStage");
    this.voiceStageCount = document.getElementById("voiceStageCount");
    this.btnQuickJoinVoiceStage = document.getElementById("btnQuickJoinVoiceStage");
    this.voiceMembersGrid = document.getElementById("voiceMembersGrid");
    this.voiceEmptyState = document.getElementById("voiceEmptyState");

    // Discord Voice Settings Modal
    this.modalVoiceSettings = document.getElementById("modalVoiceSettings");
    this.btnCloseVoiceSettings = document.getElementById("btnCloseVoiceSettings");
    this.btnSaveVoiceSettings = document.getElementById("btnSaveVoiceSettings");
    this.voiceLiveMeter = document.getElementById("voiceLiveMeter");
    this.sliderVoiceInputGain = document.getElementById("sliderVoiceInputGain");
    this.lblVoiceGainVal = document.getElementById("lblVoiceGainVal");
    this.sliderVoiceOutputVol = document.getElementById("sliderVoiceOutputVol");
    this.lblVoiceOutVal = document.getElementById("lblVoiceOutVal");
    this.chkEchoCancellation = document.getElementById("chkEchoCancellation");
    this.chkNoiseSuppression = document.getElementById("chkNoiseSuppression");
    this.chkAutoGain = document.getElementById("chkAutoGain");
    this.chkDiscordSounds = document.getElementById("chkDiscordSounds");

    // Initial setup
    this.currentAvatar.textContent = this.avatar;
    this.currentUsername.textContent = this.username;
    if (this.token) {
      this.sessionTokenVal.textContent = this.token.substring(0, 10) + "...";
      this.sessionTokenVal.style.color = "#10b981";
      this.sessionTokenVal.style.color = "#10b981";
    } else {
      this.sessionTokenVal.textContent = "未登录";
      this.sessionTokenVal.style.color = "";
    }

    this.updateQuickAdminAuthBadge();
    this.updateVoiceDockUI();
    this.renderVoiceMembersGrid();
    this.populateEmojiGrid();
    this.initSocialElements();
  }

  // ---------------- WeChat Emoji Grid ----------------
  populateEmojiGrid() {
    const emojis = [
      "😀", "😃", "😄", "😁", "😆", "😅", "🤣", "😂",
      "🙂", "🙃", "😉", "😊", "😇", "🥰", "😍", "🤩",
      "😘", "😋", "😛", "😜", "🤪", "🤫", "🤔", "🤐",
      "🤨", "😐", "😑", "😶", "😴", "😷", "🤒", "🤕",
      "🤢", "🤮", "🤧", "🥵", "🥶", "🤯", "🤠", "🥳",
      "😎", "🤓", "🧐", "🤖", "👾", "👻", "💩", "👏",
      "👍", "👎", "👊", "✊", "🤛", "🤜", "🤞", "✌️",
      "🤟", "🤘", "👌", "🤏", "👈", "👉", "👆", "👇",
      "☝️", "✋", "🤚", "🖐️", "🖖", "👋", "🤙", "💪",
      "🙏", "🤝", "❤️", "🧡", "💛", "💚", "💙", "💜",
      "💯", "🔥", "🎉", "✨", "🍕", "🍔", "🍻", "☕",
      "🎮", "⚡", "💡", "❓", "💬", "👑", "🏆", "💎"
    ];

    if (!this.emojiGrid) return;
    this.emojiGrid.innerHTML = "";
    emojis.forEach(emo => {
      const btn = document.createElement("button");
      btn.className = "emoji-btn";
      btn.type = "button";
      btn.textContent = emo;
      btn.addEventListener("click", () => {
        this.insertTextAtCursor(emo);
        this.wechatEmojiPanel.style.display = "none";
      });
      this.emojiGrid.appendChild(btn);
    });
  }

  insertTextAtCursor(text) {
    const input = this.chatInput;
    const startPos = input.selectionStart || input.value.length;
    const endPos = input.selectionEnd || input.value.length;
    input.value = input.value.substring(0, startPos) + text + input.value.substring(endPos, input.value.length);
    input.focus();
    input.selectionStart = input.selectionEnd = startPos + text.length;
  }

  // ---------------- View Mode Switcher ----------------
  applyViewMode(mode) {
    this.currentViewMode = mode;
    localStorage.setItem("arenax_view_mode", mode);

    if (this.mainWorkspace) {
      this.mainWorkspace.classList.remove("mode-chat", "mode-split", "mode-arena");
      this.mainWorkspace.classList.add(`mode-${mode}`);
      if (mode === "split") {
        const savedCollapsed = localStorage.getItem("arenax_split_sidebars_collapsed");
        if (savedCollapsed === "1" || (savedCollapsed === null && window.innerWidth < 1500)) {
          this.mainWorkspace.classList.add("sidebars-collapsed");
        } else if (savedCollapsed === "0") {
          this.mainWorkspace.classList.remove("sidebars-collapsed");
        }
      }
    }

    if (this.btnModeChat) this.btnModeChat.classList.toggle("active", mode === "chat");
    if (this.btnModeSplit) this.btnModeSplit.classList.toggle("active", mode === "split");
    if (this.btnModeArena) this.btnModeArena.classList.toggle("active", mode === "arena");

    if (this.btnToggleSplitSidebars) {
      this.btnToggleSplitSidebars.style.display = (mode === "split") ? "inline-flex" : "none";
      this.updateSplitSidebarButtonText();
    }

    if (this.lblModeStatus) {
      if (mode === "chat") {
        this.lblModeStatus.textContent = "微信全景沉浸聊天室已激活";
      } else if (mode === "split") {
        this.lblModeStatus.textContent = "双屏协同模式 (竞技场 + 微信左右并列)";
      } else {
        this.lblModeStatus.textContent = "抢答竞技场全屏模式 (零滑动一屏竞技)";
      }
    }

    if (mode === "chat" || mode === "split") {
      setTimeout(() => {
        if (this.chatScroll) this.chatScroll.scrollTop = this.chatScroll.scrollHeight;
      }, 50);
    }
  }

  updateSplitSidebarButtonText() {
    if (!this.lblSplitSidebarToggle || !this.mainWorkspace) return;
    const isCollapsed = this.mainWorkspace.classList.contains("sidebars-collapsed");
    this.lblSplitSidebarToggle.textContent = isCollapsed ? "📋 显示侧栏 (大厅/榜单)" : "🖥️ 全景宽屏双屏";
  }

  // ---------------- Event Listeners ----------------
  bindEvents() {
    // Mode Switcher
    this.btnModeChat.addEventListener("click", () => this.applyViewMode("chat"));
    this.btnModeSplit.addEventListener("click", () => this.applyViewMode("split"));
    this.btnModeArena.addEventListener("click", () => this.applyViewMode("arena"));

    // 绑定独立竞技场退出登录按钮
    const btnLogout = document.getElementById("btnLogoutArena");
    if (btnLogout) {
      btnLogout.addEventListener("click", () => {
        if (confirm("确定要退出当前账号并返回注册与认证中心吗？")) {
          localStorage.removeItem("arenax_token");
          localStorage.removeItem("arenax_username");
          localStorage.removeItem("arenax_has_logged_in");
          sessionStorage.removeItem("arenax_password");
          window.location.href = "/?mode=register";
        }
      });
    }

    if (this.btnToggleSplitSidebars) {
      this.btnToggleSplitSidebars.addEventListener("click", () => {
        if (this.mainWorkspace) {
          const isCollapsed = this.mainWorkspace.classList.toggle("sidebars-collapsed");
          localStorage.setItem("arenax_split_sidebars_collapsed", isCollapsed ? "1" : "0");
          this.updateSplitSidebarButtonText();
        }
      });
    }

    // Sound Toggle
    this.btnSoundToggle.addEventListener("click", () => {
      this.soundEnabled = !this.soundEnabled;
      this.btnSoundToggle.textContent = this.soundEnabled ? "🔊" : "🔇";
      this.showToast(this.soundEnabled ? "已开启环境音效" : "已静音", "info");
    });

    // Session drops & resumes
    this.btnSimDrop.addEventListener("click", () => this.simulateDrop());
    this.btnResumeSess.addEventListener("click", () => this.resumeSession());

    // User profile modal & Switch Account
    if (document.getElementById("userPill")) {
      document.getElementById("userPill").addEventListener("click", () => {
        if (this.username) {
          this.openUserProfile(this.username);
        } else {
          window.location.replace("/?mode=login&redirect=/arena");
        }
      });
    }
    this.btnOpenEditProfile = document.getElementById("btnOpenEditProfile");
    if (this.btnOpenEditProfile) {
      this.btnOpenEditProfile.addEventListener("click", (e) => {
        e.stopPropagation();
        this.openProfileEditModal();
      });
    }
    if (this.btnSubmitLogin) {
      this.btnSubmitLogin.addEventListener("click", () => this.handleLoginSubmit());
    }
    if (this.tabBtnLogin) {
      this.tabBtnLogin.addEventListener("click", () => this.setAuthMode("login"));
    }
    if (this.tabBtnRegister) {
      this.tabBtnRegister.addEventListener("click", () => this.setAuthMode("register"));
    }
    if (this.btnSwitchAuthMode) {
      this.btnSwitchAuthMode.addEventListener("click", () => {
        this.setAuthMode(this.authMode === "login" ? "register" : "login");
      });
    }
    if (this.btnTogglePassword) {
      this.btnTogglePassword.addEventListener("click", () => {
        this.togglePasswordVisibility(this.inputLoginPassword, this.btnTogglePassword);
      });
    }
    if (this.btnToggleConfirmPassword) {
      this.btnToggleConfirmPassword.addEventListener("click", () => {
        this.togglePasswordVisibility(this.inputRegisterPasswordConfirm, this.btnToggleConfirmPassword);
      });
    }
    if (this.btnSendEmailCodeModal) {
      this.btnSendEmailCodeModal.addEventListener("click", () => this.handleModalSendEmailCode());
    }
    if (this.btnModalDevAutofill) {
      this.btnModalDevAutofill.addEventListener("click", () => {
        if (this.modalDevCodeVal && this.inputRegisterEmailCode) {
          const code = this.modalDevCodeVal.textContent.trim();
          if (code && code !== "--") {
            this.inputRegisterEmailCode.value = code;
            this.showToast(`已快捷填入调试验证码 [${code}]`, "success");
          }
        }
      });
    }
    if (this.inputLoginUsername) {
      this.inputLoginUsername.addEventListener("keydown", (e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          this.handleLoginSubmit();
        }
      });
    }
    if (this.inputLoginPassword) {
      this.inputLoginPassword.addEventListener("keydown", (e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          this.handleLoginSubmit();
        }
      });
    }
    if (this.inputRegisterPasswordConfirm) {
      this.inputRegisterPasswordConfirm.addEventListener("keydown", (e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          this.handleLoginSubmit();
        }
      });
    }

    // Avatar selection in login modal
    document.querySelectorAll(".avatar-opt").forEach(opt => {
      opt.addEventListener("click", () => {
        document.querySelectorAll(".avatar-opt").forEach(o => o.classList.remove("selected"));
        opt.classList.add("selected");
        this.avatar = opt.dataset.avatar;
        if (this.selectedAvatarPreview) {
          this.selectedAvatarPreview.textContent = `已选: ${this.avatar}`;
        }
      });
    });

    // Room Modals & Quick Join
    this.btnOpenCreateRoom.addEventListener("click", () => this.modalCreateRoom.classList.add("open"));
    this.btnCloseCreateRoom.addEventListener("click", () => this.modalCreateRoom.classList.remove("open"));
    this.btnCancelCreateRoom.addEventListener("click", () => this.modalCreateRoom.classList.remove("open"));
    this.btnSubmitCreateRoom.addEventListener("click", () => this.handleCreateRoomSubmit());
    this.btnRefreshLobby.addEventListener("click", () => this.sendLobbyList());
    if (this.btnQuickJoinRoom) {
      this.btnQuickJoinRoom.addEventListener("click", () => this.handleQuickJoinRoom());
    }
    if (this.inputQuickRoomId) {
      this.inputQuickRoomId.addEventListener("keydown", (e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          this.handleQuickJoinRoom();
        }
      });
    }
    if (this.btnCopyRoomId) {
      this.btnCopyRoomId.addEventListener("click", () => this.handleCopyCurrentRoomId());
    }

    // Session Token Pill Copy
    const sessionPillEl = document.getElementById("sessionPill");
    if (sessionPillEl) {
      sessionPillEl.addEventListener("click", (e) => {
        if (e.target.tagName === "BUTTON") return;
        if (!this.token) {
          this.showToast("当前暂未分配 Session Token", "warning");
          return;
        }
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(this.token).then(() => {
            this.showToast(`📋 已复制完整会话 Token 至剪贴板！`, "success");
          }).catch(() => {
            this.showToast(`会话 Token: ${this.token}`, "info");
          });
        } else {
          this.showToast(`会话 Token: ${this.token}`, "info");
        }
      });
    }

    // Bots
    this.btnSpawnBots.addEventListener("click", () => this.spawnBots());
    this.btnStopBots.addEventListener("click", () => this.stopBots());

    // Quiz Actions
    this.btnGiantBuzz.addEventListener("click", () => this.handleBuzzClaim());
    this.btnStartGame.addEventListener("click", () => this.handleStartGame());
    this.btnLeaveRoom.addEventListener("click", () => this.handleLeaveRoom());
    this.optionBtns.forEach(btn => {
      btn.addEventListener("click", () => this.handleBuzzAnswer(btn.dataset.opt));
    });
    this.btnFetchReplay.addEventListener("click", () => this.fetchReplay());

    // WeChat Conversation Switching
    this.sessionItemWorld.addEventListener("click", () => this.switchConversation("world"));
    this.sessionItemRoom.addEventListener("click", () => this.switchConversation("room"));

    // Search input
    this.wechatSearchInput.addEventListener("input", (e) => this.filterContacts(e.target.value));

    // Clear Chat
    this.btnClearChat.addEventListener("click", () => {
      const key = this.getConvKey();
      this.convMessages[key] = [];
      this.chatScroll.innerHTML = "";
      this.showToast("已清空当前会话屏幕记录", "info");
    });

    // WeChat Send Button & Enter Key
    this.btnSendChat.addEventListener("click", () => this.sendWeChatMessage());
    this.chatInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        this.sendWeChatMessage();
      }
    });

    // Typing Event Broadcaster (Throttled to every 2 seconds)
    this.chatInput.addEventListener("input", () => {
      const now = Date.now();
      if (now - this.lastTypingSentTime > 2000) {
        this.lastTypingSentTime = now;
        if (this.activeConv.type === "private" && this.activeConv.targetUser) {
          this.sendMsg("CHAT_TYPING", { to: this.activeConv.targetUser, is_typing: true });
        }
      }
    });

    // Clipboard Paste Listener (Image Screenshot Support)
    window.addEventListener("paste", (e) => {
      const items = e.clipboardData && e.clipboardData.items;
      if (!items) return;
      for (const item of items) {
        if (item.type.indexOf("image") !== -1) {
          const file = item.getAsFile();
          if (file) {
            this.handleImageFile(file);
            e.preventDefault();
            break;
          }
        }
      }
    });

    // Image File Input
    this.imageFileInput.addEventListener("change", (e) => {
      const file = e.target.files && e.target.files[0];
      if (file) {
        this.handleImageFile(file);
        e.target.value = "";
      }
    });

    // Lightbox Modal Close
    this.btnCloseLightbox.addEventListener("click", () => {
      this.modalImageLightbox.classList.remove("open");
    });
    this.modalImageLightbox.addEventListener("click", (e) => {
      if (e.target === this.modalImageLightbox) {
        this.modalImageLightbox.classList.remove("open");
      }
    });

    // Emoji Panel Toggle
    this.btnEmojiToggle.addEventListener("click", (e) => {
      e.stopPropagation();
      const isVisible = this.wechatEmojiPanel.style.display === "block";
      this.wechatEmojiPanel.style.display = isVisible ? "none" : "block";
    });
    this.btnCloseEmoji.addEventListener("click", () => {
      this.wechatEmojiPanel.style.display = "none";
    });
    document.addEventListener("click", (e) => {
      if (this.wechatEmojiPanel && !this.wechatEmojiPanel.contains(e.target) && e.target !== this.btnEmojiToggle) {
        this.wechatEmojiPanel.style.display = "none";
      }
    });

    // Speech to Text (Web Speech API)
    this.btnSpeechToText.addEventListener("click", () => this.toggleSpeechRecognition());

    // Voice Mode Toggle
    this.btnToggleVoiceMode.addEventListener("click", () => {
      this.voiceMode = !this.voiceMode;
      this.btnToggleVoiceMode.classList.toggle("active", this.voiceMode);
      this.inputTextContainer.style.display = this.voiceMode ? "none" : "block";
      this.inputVoiceContainer.style.display = this.voiceMode ? "block" : "none";
      this.btnToggleVoiceMode.textContent = this.voiceMode ? "⌨️ 键盘" : "🎙️ 语音";
    });

    // Hold to speak Voice Recording
    this.btnHoldToTalk.addEventListener("mousedown", () => this.startVoiceRecording());
    this.btnHoldToTalk.addEventListener("mouseup", () => this.finishVoiceRecording());
    this.btnHoldToTalk.addEventListener("touchstart", (e) => {
      e.preventDefault();
      this.startVoiceRecording();
    });
    this.btnHoldToTalk.addEventListener("touchend", (e) => {
      e.preventDefault();
      this.finishVoiceRecording();
    });

    // Recording Overlay Controls
    this.btnCancelRecording.addEventListener("click", () => this.cancelVoiceRecording());
    this.btnFinishRecording.addEventListener("click", () => this.finishVoiceRecording());

    // Quote Reply Cancel
    this.btnCancelQuote.addEventListener("click", () => this.clearQuotedMessage());

    // Admin Panel Controls
    if (this.btnOpenAdminPanel) {
      this.btnOpenAdminPanel.addEventListener("click", () => this.openAdminPanel());
    }
    if (this.btnCloseAdminPanel) {
      this.btnCloseAdminPanel.addEventListener("click", () => this.closeAdminPanel());
    }
    if (this.modalAdminPanel) {
      this.modalAdminPanel.addEventListener("click", (e) => {
        if (e.target === this.modalAdminPanel) this.closeAdminPanel();
      });
    }
    if (this.btnRefreshAdminData) {
      this.btnRefreshAdminData.addEventListener("click", () => this.refreshAdminAll());
    }

    // Admin Tab switching
    this.adminTabBtns.forEach(btn => {
      btn.addEventListener("click", () => {
        this.switchAdminTab(btn.dataset.tab);
      });
    });

    // Admin Mute & Unmute
    if (this.btnAdminDoMute) {
      this.btnAdminDoMute.addEventListener("click", () => this.muteUserAdmin());
    }
    if (this.btnAdminDoUnmute) {
      this.btnAdminDoUnmute.addEventListener("click", () => this.unmuteUserAdmin());
    }

    // Admin Broadcast
    if (this.btnAdminSendBroadcast) {
      this.btnAdminSendBroadcast.addEventListener("click", () => this.sendAdminBroadcast());
    }

    // Admin Policy Switcher
    document.querySelectorAll(".policy-card").forEach(card => {
      card.addEventListener("click", () => {
        const mode = card.dataset.mode;
        this.setCensorMode(mode);
      });
    });

    // Admin Sandbox
    if (this.btnAdminRunSandbox) {
      this.btnAdminRunSandbox.addEventListener("click", () => this.runSandboxTest());
    }
    if (this.btnAdminClearSandbox) {
      this.btnAdminClearSandbox.addEventListener("click", () => {
        this.adminSandboxInput.value = "";
        this.sandboxResultBox.style.display = "none";
      });
    }

    // Admin Lexicon Category Filter
    document.querySelectorAll("#lexiconCatFilters .cat-pill").forEach(pill => {
      pill.addEventListener("click", () => {
        document.querySelectorAll("#lexiconCatFilters .cat-pill").forEach(p => p.classList.remove("active"));
        pill.classList.add("active");
        this.currentLexiconCat = pill.dataset.cat;
        this.filterAndRenderLexicon();
      });
    });

    // Admin Lexicon Search
    if (this.adminLexiconSearch) {
      this.adminLexiconSearch.addEventListener("input", () => this.filterAndRenderLexicon());
    }

    // Admin Add Word
    if (this.btnAdminAddWord) {
      this.btnAdminAddWord.addEventListener("click", () => this.addLexiconWord());
    }

    // Admin Audit Stream Refresh
    if (this.btnAdminRefreshAudit) {
      this.btnAdminRefreshAudit.addEventListener("click", () => this.fetchAuditLogs());
    }

    // In-situ Quick Moderation Popover
    if (this.btnQuickModPanel) {
      this.btnQuickModPanel.addEventListener("click", (e) => {
        e.stopPropagation();
        if (this.quickAdminPopover) {
          const isShown = this.quickAdminPopover.style.display === "block";
          this.quickAdminPopover.style.display = isShown ? "none" : "block";
        }
      });
    }
    if (this.btnCloseQuickAdmin) {
      this.btnCloseQuickAdmin.addEventListener("click", () => {
        if (this.quickAdminPopover) this.quickAdminPopover.style.display = "none";
      });
    }

    // Slash Commands Help
    if (this.btnSlashCmdsHelp) {
      this.btnSlashCmdsHelp.addEventListener("click", () => {
        this.handleSlashCommand("/help");
      });
    }

    // User Context Menu Actions
    if (this.btnCloseContextMenu) {
      this.btnCloseContextMenu.addEventListener("click", () => this.closeUserContextMenu());
    }
    if (this.ctxActionWhisper) {
      this.ctxActionWhisper.addEventListener("click", () => {
        if (this.ctxTargetUser) {
          this.switchConversation("private", this.ctxTargetUser);
          if (this.currentViewMode !== "chat") this.applyViewMode("chat");
        }
        this.closeUserContextMenu();
      });
    }
    if (this.ctxActionMention) {
      this.ctxActionMention.addEventListener("click", () => {
        if (this.ctxTargetUser && this.chatInput) {
          this.chatInput.value += `@${this.ctxTargetUser} `;
          this.chatInput.focus();
        }
        this.closeUserContextMenu();
      });
    }
    if (this.ctxActionCopy) {
      this.ctxActionCopy.addEventListener("click", () => {
        if (this.ctxTargetUser) {
          navigator.clipboard.writeText(this.ctxTargetUser).then(() => {
            this.showToast(`已复制昵称: ${this.ctxTargetUser}`, "info");
          });
        }
        this.closeUserContextMenu();
      });
    }
    if (this.ctxActionKick) {
      this.ctxActionKick.addEventListener("click", () => {
        if (this.ctxTargetUser) {
          this.quickKickUser(this.ctxTargetUser);
        }
      });
    }

    // Context Menu Mute Buttons
    document.querySelectorAll(".ctx-mute-btn").forEach(btn => {
      btn.addEventListener("click", () => {
        const sec = parseInt(btn.dataset.sec, 10);
        if (sec < 0) {
          this.quickUnmuteUser(this.ctxTargetUser);
        } else {
          this.quickMuteUser(this.ctxTargetUser, sec);
        }
      });
    });

    // Quick Admin Popover Action Buttons
    if (this.btnQadminSendBroadcast) {
      this.btnQadminSendBroadcast.addEventListener("click", () => {
        const text = this.qadminBroadcastInput ? this.qadminBroadcastInput.value.trim() : "";
        this.quickBroadcast(text);
      });
    }
    if (this.btnQadminExecuteMute) {
      this.btnQadminExecuteMute.addEventListener("click", () => {
        const user = this.qadminMuteUser ? this.qadminMuteUser.value.trim() : "";
        const dur = this.qadminMuteDuration ? parseInt(this.qadminMuteDuration.value, 10) : 300;
        this.quickMuteUser(user, dur);
      });
    }
    if (this.btnQadminExecuteUnmute) {
      this.btnQadminExecuteUnmute.addEventListener("click", () => {
        const user = this.qadminMuteUser ? this.qadminMuteUser.value.trim() : "";
        this.quickUnmuteUser(user);
      });
    }
    if (this.btnQadminDisbandRoom) {
      this.btnQadminDisbandRoom.addEventListener("click", () => {
        this.quickDisbandCurrentRoom();
      });
    }
    if (this.btnQuickAuthToggle) {
      this.btnQuickAuthToggle.addEventListener("click", () => {
        if (this.adminToken) {
          this.adminToken = "";
          localStorage.removeItem("arenax_admin_token");
          sessionStorage.removeItem("arenax_admin_token");
          this.updateQuickAdminAuthBadge();
          this.showToast("已退出管理特权", "info");
        } else {
          this.promptAdminPassword("请输入管理员口令激活特权：").then(pwd => {
            if (pwd) this.loginAdminWithPassword(pwd);
          });
        }
      });
    }

    // Dismiss context menu & quick admin on outside click
    document.addEventListener("click", (e) => {
      if (this.userContextMenu && this.userContextMenu.style.display !== "none") {
        if (!this.userContextMenu.contains(e.target) && !e.target.closest(".chat-sender") && !e.target.closest(".btn-mod-act") && !e.target.closest(".btn-quick-mod-user")) {
          this.closeUserContextMenu();
        }
      }
      if (this.quickAdminPopover && this.quickAdminPopover.style.display !== "none") {
        if (!this.quickAdminPopover.contains(e.target) && !e.target.closest("#btnQuickModPanel")) {
          this.quickAdminPopover.style.display = "none";
        }
      }
    });

    // Discord Voice Channel Event Bindings
    if (this.btnJoinVoiceMain) {
      this.btnJoinVoiceMain.addEventListener("click", () => this.handleJoinVoice());
    }
    if (this.btnQuickJoinVoiceStage) {
      this.btnQuickJoinVoiceStage.addEventListener("click", () => this.handleJoinVoice());
    }
    if (this.btnVoiceDisconnect) {
      this.btnVoiceDisconnect.addEventListener("click", () => this.handleLeaveVoice());
    }
    if (this.btnVoiceMute) {
      this.btnVoiceMute.addEventListener("click", () => this.toggleVoiceMute());
    }
    if (this.btnVoiceDeafen) {
      this.btnVoiceDeafen.addEventListener("click", () => this.toggleVoiceDeafen());
    }
    if (this.btnVoiceSettings) {
      this.btnVoiceSettings.addEventListener("click", () => this.openVoiceSettings());
    }
    if (this.btnCloseVoiceSettings) {
      this.btnCloseVoiceSettings.addEventListener("click", () => this.closeVoiceSettings());
    }
    if (this.btnSaveVoiceSettings) {
      this.btnSaveVoiceSettings.addEventListener("click", () => this.saveVoiceSettings());
    }
    if (this.sliderVoiceInputGain) {
      this.sliderVoiceInputGain.addEventListener("input", (e) => {
        const val = e.target.value;
        if (this.lblVoiceGainVal) this.lblVoiceGainVal.textContent = `${val}%`;
        this.voiceConfig.inputGain = parseFloat(val) / 100.0;
      });
    }
    if (this.sliderVoiceOutputVol) {
      this.sliderVoiceOutputVol.addEventListener("input", (e) => {
        const val = e.target.value;
        if (this.lblVoiceOutVal) this.lblVoiceOutVal.textContent = `${val}%`;
        this.voiceConfig.outputVol = parseFloat(val) / 100.0;
        this.voiceRemoteAudioElements.forEach(el => {
          if (!this.voiceState.isDeafened) {
            el.volume = this.voiceConfig.outputVol;
          }
        });
      });
    }

    // Global Discord Shortcuts: Ctrl+Shift+M (Mute), Ctrl+Shift+D (Deafen)
    document.addEventListener("keydown", (e) => {
      if ((e.ctrlKey || e.metaKey) && e.shiftKey) {
        if (e.key === "M" || e.key === "m") {
          e.preventDefault();
          this.toggleVoiceMute();
        } else if (e.key === "D" || e.key === "d") {
          e.preventDefault();
          this.toggleVoiceDeafen();
        }
      }
    });

    this.bindSocialEvents();
  }

  // ---------------- WeChat Conversation Switcher ----------------
  getConvKey(conv = this.activeConv) {
    if (conv.type === "world") return "world";
    if (conv.type === "room") return "room";
    if (conv.type === "private") return `private:${conv.targetUser}`;
    return "world";
  }

  switchConversation(type, targetUser = null) {
    // Save state
    if (type === "world") {
      this.activeConv = { type: "world", id: "world", name: "世界频道 (全服广播)" };
      this.activeChatAvatar.textContent = "🌐";
      this.activeChatTitle.textContent = "世界频道 (全服广播)";
      this.activeChatSubtitle.textContent = `全服 ${this.onlineUsers.length || 1} 人实时广播 | 支持语音与富媒体`;
    } else if (type === "room") {
      const roomName = this.currentRoom ? this.currentRoom.name : "房间群聊 (未加入房间)";
      this.activeConv = { type: "room", id: this.currentRoom ? this.currentRoom.id : "room", name: roomName };
      this.activeChatAvatar.textContent = "👥";
      this.activeChatTitle.textContent = roomName;
      this.activeChatSubtitle.textContent = this.currentRoom ? `房间 #${this.currentRoom.id} | 房主: ${this.currentRoom.host || '未知'}` : "请在大厅创建或加入房间后畅聊";
    } else if (type === "private" && targetUser) {
      this.activeConv = { type: "private", id: targetUser, name: targetUser, targetUser: targetUser };
      this.activeChatAvatar.textContent = "👤";
      this.activeChatTitle.textContent = `私聊: ${targetUser}`;
      this.activeChatSubtitle.textContent = "🔒 端到端定向私聊对白 (仅双方可见)";
      if (this.ws && this.ws.readyState === WebSocket.OPEN) {
        this.sendMsg("CHAT_HISTORY_REQ", { target_user: targetUser });
      }
    }

    // Update active highlight in sidebar
    this.sessionItemWorld.classList.toggle("active", this.activeConv.type === "world");
    this.sessionItemRoom.classList.toggle("active", this.activeConv.type === "room");
    document.querySelectorAll(".contact-item").forEach(item => {
      item.classList.toggle("active", this.activeConv.type === "private" && item.dataset.username === this.activeConv.targetUser);
    });

    // Clear unread badge for this conversation
    const key = this.getConvKey();
    this.convUnread[key] = 0;
    this.updateUnreadBadges();

    // Render cached messages for this conversation
    this.renderCurrentConversationMessages();
    this.chatInput.focus();
  }

  renderCurrentConversationMessages() {
    const key = this.getConvKey();
    const list = this.convMessages[key] || [];
    this.chatScroll.innerHTML = "";
    list.forEach(msgData => {
      this.renderBubbleToCanvas(msgData);
    });
    this.chatScroll.scrollTop = this.chatScroll.scrollHeight;
  }

  updateUnreadBadges() {
    let globalUnread = 0;
    Object.keys(this.convUnread).forEach(k => {
      const cnt = this.convUnread[k] || 0;
      globalUnread += cnt;
      if (k === "world") {
        this.worldUnreadBadge.textContent = cnt;
        this.worldUnreadBadge.style.display = cnt > 0 ? "flex" : "none";
      } else if (k === "room") {
        this.roomUnreadBadge.textContent = cnt;
        this.roomUnreadBadge.style.display = cnt > 0 ? "flex" : "none";
      } else if (k.startsWith("private:")) {
        const user = k.replace("private:", "");
        const badge = document.getElementById(`unread-user-${user}`);
        if (badge) {
          badge.textContent = cnt;
          badge.style.display = cnt > 0 ? "flex" : "none";
        }
      }
    });

    if (this.wechatGlobalUnread) {
      this.wechatGlobalUnread.textContent = globalUnread;
      this.wechatGlobalUnread.style.display = globalUnread > 0 ? "inline-block" : "none";
    }
  }

  filterContacts(kw) {
    const term = (kw || "").trim().toLowerCase();
    document.querySelectorAll(".contact-item").forEach(item => {
      const uname = (item.dataset.username || "").toLowerCase();
      item.style.display = uname.includes(term) ? "flex" : "none";
    });
  }

  // ---------------- WeChat Voice Recording (MediaRecorder) ----------------
  async startVoiceRecording() {
    if (this.isRecording) return;
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      this.mediaRecorder = new MediaRecorder(stream);
      this.recordedChunks = [];

      this.mediaRecorder.ondataavailable = (e) => {
        if (e.data && e.data.size > 0) {
          this.recordedChunks.push(e.data);
        }
      };

      this.mediaRecorder.onstop = () => {
        // Stop audio tracks to release microphone
        stream.getTracks().forEach(track => track.stop());
      };

      this.mediaRecorder.start();
      this.isRecording = true;
      this.recordDurationSec = 0;
      this.voiceRecordingOverlay.style.display = "flex";
      this.recordingTimeDisplay.textContent = "00:00";
      this.btnHoldToTalk.classList.add("active");
      this.btnHoldToTalk.textContent = "松开 结束发送 (或点击完成)";

      this.recordTimer = setInterval(() => {
        this.recordDurationSec++;
        const mins = String(Math.floor(this.recordDurationSec / 60)).padStart(2, "0");
        const secs = String(this.recordDurationSec % 60).padStart(2, "0");
        this.recordingTimeDisplay.textContent = `${mins}:${secs}`;
        if (this.recordDurationSec >= 60) {
          this.finishVoiceRecording();
        }
      }, 1000);
    } catch (err) {
      console.warn("Microphone access denied or unavailable:", err);
      this.showToast("无法获取麦克风权限，请检查系统设置与浏览器授权", "error");
    }
  }

  finishVoiceRecording() {
    if (!this.isRecording || !this.mediaRecorder) return;
    this.isRecording = false;
    clearInterval(this.recordTimer);
    this.voiceRecordingOverlay.style.display = "none";
    this.btnHoldToTalk.classList.remove("active");
    this.btnHoldToTalk.textContent = "按住 说话 (或点击开始录音)";

    const duration = Math.max(1, this.recordDurationSec);

    this.mediaRecorder.onstop = () => {
      const blob = new Blob(this.recordedChunks, { type: "audio/webm" });
      const reader = new FileReader();
      reader.onloadend = () => {
        const base64Audio = reader.result;
        this.sendVoiceMessage(base64Audio, duration);
      };
      reader.readAsDataURL(blob);
    };
    this.mediaRecorder.stop();
  }

  cancelVoiceRecording() {
    if (!this.isRecording || !this.mediaRecorder) return;
    this.isRecording = false;
    clearInterval(this.recordTimer);
    this.voiceRecordingOverlay.style.display = "none";
    this.btnHoldToTalk.classList.remove("active");
    this.btnHoldToTalk.textContent = "按住 说话 (或点击开始录音)";
    try {
      this.mediaRecorder.stop();
    } catch (e) {}
    this.recordedChunks = [];
    this.showToast("已取消录音发送", "info");
  }

  sendVoiceMessage(base64Audio, durationSec) {
    const durationLabel = `${durationSec}"`;
    const payload = {
      content: `[语音 ${durationLabel}]`,
      msg_type: "voice",
      voice_data: base64Audio,
      duration: durationSec,
      msg_id: `msg-${Date.now()}-${Math.random().toString(16).substring(2, 8)}`
    };

    if (this.replyingTo) {
      payload.reply_to = this.replyingTo;
      this.clearQuotedMessage();
    }

    if (this.activeConv.type === "world") {
      this.sendMsg("CHAT_WORLD", payload);
    } else if (this.activeConv.type === "room") {
      this.sendMsg("CHAT_ROOM", payload);
    } else if (this.activeConv.type === "private" && this.activeConv.targetUser) {
      payload.to = this.activeConv.targetUser;
      this.sendMsg("CHAT_PRIVATE", payload);
      // Append self private message
      this.handleIncomingChatMessage({
        ...payload,
        from: this.username,
        role: this.role,
        isSelf: true
      }, "private:" + this.activeConv.targetUser);
    }
  }

  // ---------------- Image Attachment Handling ----------------
  handleImageFile(file) {
    if (!file || !file.type.startsWith("image/")) {
      this.showToast("请选择有效的图片文件", "warning");
      return;
    }
    if (file.size > 5 * 1024 * 1024) {
      this.showToast("图片大小超过 5MB，请上传较小尺寸图片", "warning");
      return;
    }

    const reader = new FileReader();
    reader.onload = (e) => {
      const base64Img = e.target.result;
      this.sendImageMessage(base64Img);
    };
    reader.readAsDataURL(file);
  }

  sendImageMessage(base64Img) {
    const payload = {
      content: "[图片]",
      msg_type: "image",
      image_data: base64Img,
      msg_id: `msg-${Date.now()}-${Math.random().toString(16).substring(2, 8)}`
    };

    if (this.replyingTo) {
      payload.reply_to = this.replyingTo;
      this.clearQuotedMessage();
    }

    if (this.activeConv.type === "world") {
      this.sendMsg("CHAT_WORLD", payload);
    } else if (this.activeConv.type === "room") {
      this.sendMsg("CHAT_ROOM", payload);
    } else if (this.activeConv.type === "private" && this.activeConv.targetUser) {
      payload.to = this.activeConv.targetUser;
      this.sendMsg("CHAT_PRIVATE", payload);
      this.handleIncomingChatMessage({
        ...payload,
        from: this.username,
        role: this.role,
        isSelf: true
      }, "private:" + this.activeConv.targetUser);
    }
    this.showToast("图片已发送", "success");
  }

  // ---------------- WeChat Outbound Message Sending ----------------
  async sendWeChatMessage() {
    const text = this.chatInput.value.trim();
    if (!text) return;

    // Check for Slash Commands (快捷斜杠管理指令，无需进入中控)
    if (text.startsWith("/")) {
      const handled = await this.handleSlashCommand(text);
      if (handled) {
        this.chatInput.value = "";
        this.chatInput.focus();
        return;
      }
    }

    const payload = {
      content: text,
      msg_type: "text",
      msg_id: `msg-${Date.now()}-${Math.random().toString(16).substring(2, 8)}`
    };

    if (this.replyingTo) {
      payload.reply_to = this.replyingTo;
      this.clearQuotedMessage();
    }

    if (this.activeConv.type === "world") {
      this.sendMsg("CHAT_WORLD", payload);
    } else if (this.activeConv.type === "room") {
      if (!this.currentRoom) {
        // Fallback to world if not in room
        this.sendMsg("CHAT_WORLD", payload);
      } else {
        this.sendMsg("CHAT_ROOM", payload);
      }
    } else if (this.activeConv.type === "private" && this.activeConv.targetUser) {
      payload.to = this.activeConv.targetUser;
      this.sendMsg("CHAT_PRIVATE", payload);
      // Append self private message
      this.handleIncomingChatMessage({
        ...payload,
        from: this.username,
        role: this.role,
        isSelf: true
      }, "private:" + this.activeConv.targetUser);
    }

    this.chatInput.value = "";
    this.chatInput.focus();
  }

  // ---------------- Quote Reply Logic ----------------
  setQuotedMessage(data) {
    this.replyingTo = {
      msg_id: data.msg_id,
      from: data.from,
      content: data.msg_type === "voice" ? `[语音 ${data.duration || ''}"]` : (data.msg_type === "image" ? "[图片]" : data.content)
    };
    this.quoteSenderLabel.textContent = `@${data.from}:`;
    this.quoteTextLabel.textContent = this.replyingTo.content.substring(0, 45);
    this.wechatQuoteBar.style.display = "flex";
    this.chatInput.focus();
  }

  clearQuotedMessage() {
    this.replyingTo = null;
    this.wechatQuoteBar.style.display = "none";
  }

  // ---------------- Message Recall Logic ----------------
  recallMessage(msgId) {
    const channel = this.activeConv.type;
    const to = this.activeConv.targetUser;
    this.sendMsg("CHAT_RECALL", {
      msg_id: msgId,
      channel: channel,
      to: to
    });
    this.showToast("已发送撤回请求", "info");
  }

  onMessageRecalled(data) {
    const msgId = data.msg_id;
    const fromUser = data.from;
    const text = fromUser === this.username ? "你撤回了一条消息" : `${fromUser} 撤回了一条消息`;

    // Replace in DOM
    const el = document.querySelector(`[data-msg-id="${msgId}"]`);
    if (el) {
      el.className = "chat-msg system";
      el.innerHTML = `<div class="chat-bubble">ℹ️ ${text}</div>`;
    }

    // Update in memory cache
    Object.keys(this.convMessages).forEach(k => {
      this.convMessages[k] = this.convMessages[k].map(m => {
        if (m.msg_id === msgId) {
          return { ...m, isRecalled: true, recallText: text };
        }
        return m;
      });
    });
  }

  // ---------------- Inbound Chat Message Dispatcher ----------------
  handleIncomingChatMessage(data, convKey) {
    // Save to memory cache
    if (!this.convMessages[convKey]) {
      this.convMessages[convKey] = [];
    }
    this.convMessages[convKey].push(data);

    // Limit cache size per conversation to 300 messages
    if (this.convMessages[convKey].length > 300) {
      this.convMessages[convKey].shift();
    }

    const currentKey = this.getConvKey();
    const isCurrentActive = currentKey === convKey;

    if (isCurrentActive) {
      this.renderBubbleToCanvas(data);
      this.chatScroll.scrollTop = this.chatScroll.scrollHeight;
    } else {
      // Increment unread badge
      this.convUnread[convKey] = (this.convUnread[convKey] || 0) + 1;
      this.updateUnreadBadges();
      if (!data.isSelf) {
        this.showToast(`收到新消息: ${data.from}: ${data.content.substring(0, 20)}`, "info");
      }
    }

    // Update session snippet & time in sidebar
    const timeStr = new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    const previewText = `${data.from}: ${data.content}`;

    if (convKey === "world") {
      this.worldLastMsg.textContent = previewText;
      this.worldLastTime.textContent = timeStr;
    } else if (convKey === "room") {
      this.roomLastMsg.textContent = previewText;
      this.roomLastTime.textContent = timeStr;
    } else if (convKey.startsWith("private:")) {
      const peer = convKey.replace("private:", "");
      const previewEl = document.getElementById(`preview-user-${peer}`);
      const timeEl = document.getElementById(`time-user-${peer}`);
      if (previewEl) previewEl.textContent = previewText;
      if (timeEl) timeEl.textContent = timeStr;
    }

    if (!data.isSelf) {
      this.playChatSound();
    }
  }

  // ---------------- Message Rendering Engine ----------------
  renderBubbleToCanvas(data) {
    if (data.isRecalled) {
      const recallEl = document.createElement("div");
      recallEl.className = "chat-msg system";
      recallEl.innerHTML = `<div class="chat-bubble">ℹ️ ${data.recallText || '消息已撤回'}</div>`;
      this.chatScroll.appendChild(recallEl);
      return;
    }

    const msg = document.createElement("div");
    msg.className = `chat-msg ${data.isSelf ? 'self' : ''}`;
    if (data.msg_id) {
      msg.dataset.msgId = data.msg_id;
    }

    const timeStr = new Date(data.timestamp ? data.timestamp * 1000 : Date.now()).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    const roleTag = data.role === "spectator" ? "👁️ 观战" : "🎮 选手";

    // Quoted reply snippet HTML
    let quoteHtml = "";
    if (data.reply_to) {
      quoteHtml = `
        <div class="msg-quote-snippet">
          <b>${this.escapeHtml(data.reply_to.from)}:</b> ${this.escapeHtml(data.reply_to.content)}
        </div>
      `;
    }

    // Message Body according to msg_type
    let bodyHtml = "";
    if (data.msg_type === "voice" && data.voice_data) {
      const dur = data.duration || 1;
      const widthPx = Math.min(260, Math.max(90, 70 + dur * 8));
      bodyHtml = `
        <div class="voice-bubble" style="width:${widthPx}px" title="点击播放语音">
          <div class="voice-wave-icon">
            <span></span><span></span><span></span>
          </div>
          <span class="voice-duration-badge">${dur}"</span>
          ${!data.isSelf && !data.isVoiceListened ? `<span class="voice-unread-dot"></span>` : ''}
        </div>
      `;
    } else if (data.msg_type === "image" && data.image_data) {
      bodyHtml = `
        <div class="image-bubble" title="点击查看大图">
          <img src="${data.image_data}" alt="聊天图片">
        </div>
      `;
    } else {
      // Normal text message
      bodyHtml = `<div>${this.escapeHtml(data.content)}</div>`;
    }

    // Hover Action Bar (Quote, Recall, Copy, Moderation)
    const canRecall = data.isSelf;
    const actionsHtml = `
      <div class="msg-hover-actions">
        <button class="action-btn-mini btn-quote-act" title="引用此消息">↩ 引用</button>
        ${canRecall ? `<button class="action-btn-mini btn-recall-act" title="2分钟内撤回">↪ 撤回</button>` : ''}
        ${!canRecall ? `<button class="action-btn-mini btn-mod-act" title="快捷管制与互动 (无需进入中控)">⚡ 操作</button>` : ''}
        <button class="action-btn-mini btn-copy-act" title="复制文本">📋 复制</button>
      </div>
    `;

    msg.innerHTML = `
      ${actionsHtml}
      <div class="chat-msg-header">
        <span class="chat-sender" title="点击呼出快捷互动与管制操作">${this.escapeHtml(data.from)}</span>
        <span class="badge">${roleTag}</span>
        <span>${timeStr}</span>
      </div>
      <div class="chat-bubble">
        ${quoteHtml}
        ${bodyHtml}
      </div>
    `;

    // Bind Voice Playback
    const voiceBubble = msg.querySelector(".voice-bubble");
    if (voiceBubble && data.voice_data) {
      voiceBubble.addEventListener("click", () => {
        this.playVoiceAudio(voiceBubble, data);
      });
    }

    // Bind Image Lightbox
    const imgBubble = msg.querySelector(".image-bubble img");
    if (imgBubble) {
      imgBubble.addEventListener("click", () => {
        this.lightboxImg.src = data.image_data;
        this.modalImageLightbox.classList.add("open");
      });
    }

    // Bind In-situ Moderation / Context Menu on Sender Click
    const senderEl = msg.querySelector(".chat-sender");
    if (senderEl) {
      senderEl.style.cursor = "pointer";
      senderEl.title = "点击查看个人主页与社交卡片";
      senderEl.addEventListener("click", (e) => {
        e.stopPropagation();
        this.openUserProfile(data.from);
      });
    }

    const btnMod = msg.querySelector(".btn-mod-act");
    if (btnMod) {
      btnMod.addEventListener("click", (e) => {
        e.stopPropagation();
        this.openUserContextMenu(e, data.from, data.role);
      });
    }

    // Bind Actions
    const btnQuote = msg.querySelector(".btn-quote-act");
    if (btnQuote) {
      btnQuote.addEventListener("click", () => this.setQuotedMessage(data));
    }
    const btnRecall = msg.querySelector(".btn-recall-act");
    if (btnRecall && data.msg_id) {
      btnRecall.addEventListener("click", () => this.recallMessage(data.msg_id));
    }
    const btnCopy = msg.querySelector(".btn-copy-act");
    if (btnCopy) {
      btnCopy.addEventListener("click", () => {
        navigator.clipboard.writeText(data.content);
        this.showToast("已复制到剪贴板", "info");
      });
    }

    this.chatScroll.appendChild(msg);
  }

  playVoiceAudio(bubbleEl, data) {
    try {
      const audio = new Audio(data.voice_data);
      bubbleEl.classList.add("playing");
      data.isVoiceListened = true;
      const dot = bubbleEl.querySelector(".voice-unread-dot");
      if (dot) dot.remove();

      audio.onended = () => {
        bubbleEl.classList.remove("playing");
      };
      audio.onerror = () => {
        bubbleEl.classList.remove("playing");
        this.showToast("语音播放失败", "warning");
      };
      audio.play();
    } catch (e) {
      bubbleEl.classList.remove("playing");
      console.warn("Audio playback error:", e);
    }
  }

  // ---------------- WebSocket Connection ----------------
  connect() {
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    const wsUrl = `${proto}//${location.host}/ws?client_id=${encodeURIComponent(this.username)}`;

    this.connStatusText.textContent = "连接中...";
    this.pulseDot.style.backgroundColor = "#f59e0b"; // amber

    this.ws = new WebSocket(wsUrl);

    this.ws.onopen = () => {
      this.isConnected = true;
      this.connStatusText.textContent = "TCP 服务已连接";
      this.pulseDot.style.backgroundColor = "#10b981"; // emerald
      this.showToast("已连接到后端 TCP 通信引擎", "success");

      if (this.token) {
        this.resumeSession();
      } else {
        this.sendLogin();
      }

      this.startPingLoop();
    };

    this.ws.onmessage = (event) => {
      try {
        const msg = JSON.parse(event.data);
        this.handleIncomingMessage(msg);
      } catch (e) {
        console.error("Malformed message frame received:", event.data, e);
      }
    };

    this.ws.onclose = () => {
      this.isConnected = false;
      this.connStatusText.textContent = "连接断开 (可恢复)";
      this.pulseDot.style.backgroundColor = "#f43f5e"; // rose
      this.stopPingLoop();
    };

    this.ws.onerror = (err) => {
      console.warn("WebSocket error:", err);
    };
  }

  // ---------------- Outbound Helpers ----------------
  sendMsg(msgType, data = {}, reqId = null) {
    if (!this.ws || this.ws.readyState !== WebSocket.OPEN) {
      this.showToast("网络未连接，操作无法发送", "error");
      return null;
    }
    const requestId = reqId || `req-${Math.random().toString(16).substring(2, 10)}`;
    const packet = {
      type: msgType,
      request_id: requestId,
      session_id: this.token || "",
      seq: Date.now(),
      timestamp: Date.now() / 1000,
      data: data
    };
    this.ws.send(JSON.stringify(packet));
    return requestId;
  }

  showLoginModal(alertText = "") {
    if (alertText) {
      this.showToast(alertText, "error");
    }
    setTimeout(() => {
      window.location.replace("/?mode=login&redirect=/arena");
    }, 600);
  }

  async initTurnstile() {
    try {
      const resp = await fetch("/api/auth/config");
      if (resp.ok) {
        const cfg = await resp.json();
        if (cfg.turnstile_sitekey) {
          this.turnstileSitekey = cfg.turnstile_sitekey;
        }
        if (typeof cfg.turnstile_enabled === "boolean") {
          this.turnstileEnabled = cfg.turnstile_enabled;
        }
      }
    } catch (e) {
      console.warn("[Turnstile] Failed to fetch auth config, using fallback sitekey:", e);
    }

    if (!this.turnstileEnabled) {
      if (this.turnstileBox) this.turnstileBox.style.display = "none";
      this.cfToken = "turnstile_disabled";
      return;
    }

    // 状态重置
    this.cfToken = null;
    if (this.turnstileStatusText) {
      this.turnstileStatusText.className = "cf-status pending";
      this.turnstileStatusText.textContent = "待核验";
    }
    if (this.turnstileBox) {
      this.turnstileBox.classList.remove("verified");
    }

    // 异步探测 Turnstile 脚本并显式渲染
    let attempts = 0;
    const checkAndRender = () => {
      attempts++;
      if (window.turnstile && this.cfTurnstileWidget) {
        try {
          if (this.turnstileWidgetId !== null) {
            window.turnstile.reset(this.turnstileWidgetId);
          } else {
            this.turnstileWidgetId = window.turnstile.render("#cfTurnstileWidget", {
              sitekey: this.turnstileSitekey,
              theme: "dark",
              callback: (token) => this.onTurnstileSuccess(token),
              "error-callback": () => this.onTurnstileError(),
              "expired-callback": () => this.onTurnstileExpired()
            });
          }
        } catch (err) {
          console.warn("[Turnstile] Render error:", err);
        }
      } else if (attempts < 25) {
        setTimeout(checkAndRender, 200);
      } else {
        console.warn("[Turnstile] Script load timeout, fallback for offline/test environment");
        this.cfToken = "mock_turnstile_pass";
        if (this.turnstileStatusText) {
          this.turnstileStatusText.className = "cf-status success";
          this.turnstileStatusText.textContent = "测试环境已通过";
        }
        if (this.turnstileBox) {
          this.turnstileBox.classList.add("verified");
        }
      }
    };
    checkAndRender();
  }

  onTurnstileSuccess(token) {
    this.cfToken = token;
    if (this.turnstileStatusText) {
      this.turnstileStatusText.className = "cf-status success";
      this.turnstileStatusText.textContent = "已通过人机安全验证";
    }
    if (this.turnstileBox) {
      this.turnstileBox.classList.add("verified");
    }
    if (this.loginAlertBanner) {
      this.loginAlertBanner.style.display = "none";
    }
  }

  onTurnstileError() {
    this.cfToken = null;
    if (this.turnstileStatusText) {
      this.turnstileStatusText.className = "cf-status pending";
      this.turnstileStatusText.textContent = "验证异常，请重试";
    }
    if (this.turnstileBox) {
      this.turnstileBox.classList.remove("verified");
    }
  }

  onTurnstileExpired() {
    this.cfToken = null;
    if (this.turnstileStatusText) {
      this.turnstileStatusText.className = "cf-status pending";
      this.turnstileStatusText.textContent = "验证已过期，请刷新";
    }
    if (this.turnstileBox) {
      this.turnstileBox.classList.remove("verified");
    }
    if (window.turnstile && this.turnstileWidgetId !== null) {
      window.turnstile.reset(this.turnstileWidgetId);
    }
  }

  togglePasswordVisibility(inputEl, btnEl) {
    if (!inputEl) return;
    if (inputEl.type === "password") {
      inputEl.type = "text";
      if (btnEl) btnEl.textContent = "🙈";
    } else {
      inputEl.type = "password";
      if (btnEl) btnEl.textContent = "👁️";
    }
  }

  setAuthMode(mode) {
    this.authMode = mode;
    if (this.loginAlertBanner) {
      this.loginAlertBanner.style.display = "none";
    }

    if (mode === "login") {
      if (this.tabBtnLogin) this.tabBtnLogin.classList.add("active");
      if (this.tabBtnRegister) this.tabBtnRegister.classList.remove("active");
      if (this.groupConfirmPassword) this.groupConfirmPassword.style.display = "none";
      if (this.groupRegisterAvatar) this.groupRegisterAvatar.style.display = "none";
      if (this.groupRegisterRole) this.groupRegisterRole.style.display = "none";
      if (this.groupRegisterEmail) this.groupRegisterEmail.style.display = "none";
      if (this.groupRegisterEmailCode) this.groupRegisterEmailCode.style.display = "none";
      if (this.modalDevCodeHintBox) this.modalDevCodeHintBox.style.display = "none";
      if (this.btnSubmitLogin) this.btnSubmitLogin.textContent = "🚀 立即登录并进入大厅";
      if (this.authSwitchPrompt) this.authSwitchPrompt.textContent = "还没有账号？";
      if (this.btnSwitchAuthMode) this.btnSwitchAuthMode.textContent = "立即注册新账号";
    } else {
      if (this.tabBtnRegister) this.tabBtnRegister.classList.add("active");
      if (this.tabBtnLogin) this.tabBtnLogin.classList.remove("active");
      if (this.groupConfirmPassword) this.groupConfirmPassword.style.display = "block";
      if (this.groupRegisterAvatar) this.groupRegisterAvatar.style.display = "block";
      if (this.groupRegisterRole) this.groupRegisterRole.style.display = "block";
      if (this.groupRegisterEmail) this.groupRegisterEmail.style.display = "block";
      if (this.groupRegisterEmailCode) this.groupRegisterEmailCode.style.display = "block";
      if (this.btnSubmitLogin) this.btnSubmitLogin.textContent = "✨ 立即注册并进入大厅";
      if (this.authSwitchPrompt) this.authSwitchPrompt.textContent = "已有账号？";
      if (this.btnSwitchAuthMode) this.btnSwitchAuthMode.textContent = "返回账号登录";
    }
  }

  startModalEmailCooldown(seconds = 60) {
    if (this.modalEmailCooldownTimer) clearInterval(this.modalEmailCooldownTimer);
    let remaining = seconds;
    if (this.btnSendEmailCodeModal) this.btnSendEmailCodeModal.disabled = true;
    if (this.lblModalEmailCodeTimer) {
      this.lblModalEmailCodeTimer.style.display = "inline";
      this.lblModalEmailCodeTimer.textContent = `${remaining}s 后可重发`;
    }
    if (this.btnSendEmailCodeModal) this.btnSendEmailCodeModal.textContent = `${remaining}s`;

    this.modalEmailCooldownTimer = setInterval(() => {
      remaining -= 1;
      if (remaining <= 0) {
        clearInterval(this.modalEmailCooldownTimer);
        this.modalEmailCooldownTimer = null;
        if (this.btnSendEmailCodeModal) {
          this.btnSendEmailCodeModal.disabled = false;
          this.btnSendEmailCodeModal.textContent = "获取验证码";
        }
        if (this.lblModalEmailCodeTimer) this.lblModalEmailCodeTimer.style.display = "none";
      } else {
        if (this.btnSendEmailCodeModal) this.btnSendEmailCodeModal.textContent = `${remaining}s`;
        if (this.lblModalEmailCodeTimer) this.lblModalEmailCodeTimer.textContent = `${remaining}s 后可重发`;
      }
    }, 1000);
  }

  async handleModalSendEmailCode() {
    const email = (this.inputRegisterEmail ? this.inputRegisterEmail.value : "").trim();
    if (!email) {
      this.showLoginError("⚠️ 请先输入接收验证码的电子邮箱！");
      if (this.inputRegisterEmail) this.inputRegisterEmail.focus();
      return;
    }
    const emailRegex = /^[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)+$/;
    if (!emailRegex.test(email)) {
      this.showLoginError("⚠️ 电子邮箱格式不正确 (如 user@example.com)！");
      if (this.inputRegisterEmail) this.inputRegisterEmail.focus();
      return;
    }

    if (this.turnstileEnabled && !this.cfToken) {
      this.showLoginError("⚠️ 请先完成下方 Cloudflare 人机审查后再获取验证码！");
      return;
    }

    if (this.btnSendEmailCodeModal) this.btnSendEmailCodeModal.disabled = true;
    if (this.btnSendEmailCodeModal) this.btnSendEmailCodeModal.textContent = "发送中...";

    try {
      const resp = await fetch("/api/auth/send-email-code", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          email: email,
          purpose: "register",
          cf_token: this.cfToken || ""
        })
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        const errorDetail = data.detail || data.message || `发送失败 (HTTP ${resp.status})`;
        this.showLoginError(`❌ ${errorDetail}`);
        if (this.btnSendEmailCodeModal) {
          this.btnSendEmailCodeModal.disabled = false;
          this.btnSendEmailCodeModal.textContent = "获取验证码";
        }
        return;
      }

      this.showToast(data.message || "验证码已成功发送至邮箱！", "success");
      this.startModalEmailCooldown(data.cooldown || 60);

      if (data.dev_code && this.modalDevCodeHintBox && this.modalDevCodeVal) {
        this.modalDevCodeVal.textContent = data.dev_code;
        this.modalDevCodeHintBox.style.display = "flex";
      }
      if (this.inputRegisterEmailCode) this.inputRegisterEmailCode.focus();
    } catch (err) {
      console.error("Modal send email code error:", err);
      this.showLoginError("❌ 网络连接异常，无法发送验证码，请重试");
      if (this.btnSendEmailCodeModal) {
        this.btnSendEmailCodeModal.disabled = false;
        this.btnSendEmailCodeModal.textContent = "获取验证码";
      }
    }
  }

  showLoginError(text) {
    if (this.loginAlertBanner) {
      this.loginAlertBanner.textContent = text;
      this.loginAlertBanner.style.display = "block";
    }
  }

  handleLoginSubmit() {
    const rawName = this.inputLoginUsername ? this.inputLoginUsername.value.trim() : "";
    const rawPwd = this.inputLoginPassword ? this.inputLoginPassword.value : "";
    const confirmPwd = this.inputRegisterPasswordConfirm ? this.inputRegisterPasswordConfirm.value : "";

    if (!rawName) {
      this.showLoginError("⚠️ 请先输入您的账号名称！");
      if (this.inputLoginUsername) this.inputLoginUsername.focus();
      return;
    }

    if (rawName.length < 2 || rawName.length > 20) {
      this.showLoginError("⚠️ 账号名称长度必须在 2 ~ 20 个字符之间！");
      return;
    }

    if (!rawPwd || rawPwd.length < 4) {
      this.showLoginError("⚠️ 请输入账号密码 (长度至少 4 位字符)！");
      if (this.inputLoginPassword) this.inputLoginPassword.focus();
      return;
    }

    if (this.authMode === "register") {
      const email = (this.inputRegisterEmail ? this.inputRegisterEmail.value : "").trim();
      const emailCode = (this.inputRegisterEmailCode ? this.inputRegisterEmailCode.value : "").trim();
      const emailRegex = /^[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)+$/;

      if (!email || !emailRegex.test(email)) {
        this.showLoginError("⚠️ 注册必须提供有效的电子邮箱 (如 user@example.com)！");
        if (this.inputRegisterEmail) this.inputRegisterEmail.focus();
        return;
      }
      if (!emailCode || emailCode.length !== 6) {
        this.showLoginError("⚠️ 请输入 6 位有效的邮箱安全验证码！");
        if (this.inputRegisterEmailCode) this.inputRegisterEmailCode.focus();
        return;
      }
      if (rawPwd !== confirmPwd) {
        this.showLoginError("⚠️ 两次输入的密码不一致，请核对后重新输入！");
        if (this.inputRegisterPasswordConfirm) this.inputRegisterPasswordConfirm.focus();
        return;
      }
      this.registerEmail = email;
      this.registerEmailCode = emailCode;
      const roleRadio = document.querySelector('input[name="loginRole"]:checked');
      this.role = roleRadio ? roleRadio.value : "player";
      localStorage.setItem("arenax_role", this.role);
    }

    if (this.turnstileEnabled && !this.cfToken) {
      this.showLoginError("⚠️ 请先完成 Cloudflare 人机安全审查！");
      return;
    }

    this.username = rawName;
    this.currentPassword = rawPwd;
    sessionStorage.setItem("arenax_password", rawPwd);
    localStorage.setItem("arenax_username", rawName);
    localStorage.setItem("arenax_avatar", this.avatar);
    localStorage.setItem("arenax_has_logged_in", "true");
    this.hasLoggedIn = true;

    this.updateProfileUI();

    if (this.modalLogin) {
      this.modalLogin.classList.remove("open");
    }

    const actionText = this.authMode === "register" ? "注册" : "登录";
    this.showToast(`正在${actionText}并接入竞技场，${this.avatar} ${this.username}...`, "info");

    if (!this.isConnected || !this.ws || this.ws.readyState !== WebSocket.OPEN) {
      this.connect();
    } else {
      this.sendLogin();
    }
  }

  handleSwitchAccount() {
    this.showToast("已退出当前会话，请重新登录或注册", "info");
    this.token = null;
    this.currentPassword = "";
    sessionStorage.removeItem("arenax_password");
    localStorage.removeItem("arenax_password");
    this.cfToken = null;
    localStorage.removeItem("arenax_token");
    localStorage.removeItem("arenax_has_logged_in");
    this.hasLoggedIn = false;
    if (this.ws) {
      this.ws.close();
    }
    this.updateProfileUI();
    window.location.href = "/?mode=login&redirect=/arena";
  }

  updateProfileUI() {
    if (this.currentAvatar) {
      if (this.avatar && (this.avatar.startsWith("/") || this.avatar.startsWith("http") || this.avatar.includes("."))) {
        this.currentAvatar.innerHTML = `<img src="${this.avatar}" class="nav-avatar-img" alt="avatar" style="width:24px;height:24px;border-radius:50%;object-fit:cover;">`;
      } else {
        this.currentAvatar.textContent = this.avatar || "🦊";
      }
    }
    if (this.currentUsername) this.currentUsername.textContent = this.username || "未登录";
    if (this.currentRoleBadge) {
      this.currentRoleBadge.textContent = this.role === "spectator" ? "观战" : "选手";
      this.currentRoleBadge.className = `role-badge ${this.role === "spectator" ? "role-spectator" : "role-player"}`;
    }
  }

  sendLogin() {
    // 独立竞技场：用户已在前置认证门户完成鉴权与人机审核，直接透传登录凭证
    const payload = {
      username: this.username,
      password: this.currentPassword || "",
      avatar: this.avatar,
      cf_token: this.cfToken || "",
      is_register: false,
      require_cf: false
    };
    this.sendMsg("LOGIN", payload);
  }

  resumeSession() {
    if (!this.isConnected || !this.ws || this.ws.readyState !== WebSocket.OPEN) {
      this.showToast("正在建立底层网络连接并恢复会话...", "info");
      this.connect();
      return;
    }
    if (!this.token) {
      this.showToast("暂无可恢复的会话 Token，正在以新会话登录...", "info");
      this.sendLogin();
      return;
    }
    this.showToast(`正在携带 Token 恢复会话: ${this.token.substring(0, 8)}...`, "info");
    this.sendMsg("RECONNECT", { session_id: this.token, username: this.username });
  }

  simulateDrop() {
    if (!this.isConnected) {
      this.showToast("当前连接已断开", "warning");
      return;
    }
    this.showToast("模拟客户端网络异常中断！服务端已开启 60 秒宽限期保护...", "warning");
    this.ws.close();
  }

  sendLobbyList() {
    this.sendMsg("LOBBY_LIST");
  }

  handleCreateRoomSubmit() {
    const name = this.inputNewRoomName.value.trim();
    if (!name) {
      this.showToast("请输入房间名称！名称不能为空", "warning");
      if (this.inputNewRoomName) this.inputNewRoomName.focus();
      return;
    }
    const customRoomId = this.inputNewRoomId ? this.inputNewRoomId.value.trim() : "";
    const maxPlayers = parseInt(this.selectMaxPlayers.value, 10) || 8;
    const roleRadio = document.querySelector('input[name="createRole"]:checked');
    this.role = roleRadio ? roleRadio.value : "player";

    const payload = {
      name: name,
      max_players: maxPlayers,
      role: this.role
    };
    if (customRoomId) {
      payload.room_id = customRoomId;
    }

    this.sendMsg("CREATE_ROOM", payload);
    this.modalCreateRoom.classList.remove("open");
  }

  handleQuickJoinRoom() {
    const roomId = this.inputQuickRoomId ? this.inputQuickRoomId.value.trim() : "";
    if (!roomId) {
      this.showToast("请输入房间号 (如 666 或 8888)", "warning");
      if (this.inputQuickRoomId) this.inputQuickRoomId.focus();
      return;
    }
    this.showToast(`正在核对并进入房间 #${roomId} ...`, "info");
    this.role = "player";
    this.sendMsg("JOIN_ROOM", { room_id: roomId, role: "player", auto_create: false });
    if (this.inputQuickRoomId) this.inputQuickRoomId.value = "";
  }

  handleCopyCurrentRoomId() {
    if (!this.currentRoom || !this.currentRoom.id) return;
    const roomId = this.currentRoom.id;
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(roomId).then(() => {
        this.showToast(`📋 已复制房间号 #${roomId}！好友在主界面输入该号码即可直连加入！`, "success");
      }).catch(() => {
        this.showToast(`房间号为: ${roomId}`, "info");
      });
    } else {
      this.showToast(`房间号为: ${roomId}`, "info");
    }
  }

  handleJoinRoom(roomId, role = "player") {
    this.role = role;
    this.sendMsg("JOIN_ROOM", { room_id: roomId, role: role, auto_create: false });
  }

  handleLeaveRoom() {
    if (!this.currentRoom) return;
    this.sendMsg("LEAVE_ROOM", { room_id: this.currentRoom.id });
  }

  handleStartGame() {
    if (!this.currentRoom) return;
    const players = this.currentRoom.players || [];
    const members = this.currentRoom.members || [];
    const count = Math.max(
      players.length,
      members.length,
      this.currentRoom.player_count || 0,
      this.currentRoom.member_count || 0
    );
    if (count < 2) {
      this.showToast("⚠️ 抢答竞赛至少需要 2 名选手！请点击右上角「+AI 对战机器人」添加练习伙伴", "warning");
      return;
    }
    this.sendMsg("GAME_START", { room_id: this.currentRoom.id });
  }

  handleBuzzClaim() {
    if (!this.currentRoom) return;
    this.playBuzzSound();
    this.sendMsg("BUZZ_CLAIM", { room_id: this.currentRoom.id });
  }

  handleBuzzAnswer(opt) {
    if (!this.currentRoom) return;
    this.sendMsg("BUZZ_ANSWER", { room_id: this.currentRoom.id, answer: opt });
    this.setOptionButtonsDisabled(true);
  }

  fetchReplay() {
    if (!this.currentRoom) {
      this.showToast("请先加入一个房间后再查看对局复盘", "warning");
      return;
    }
    this.sendMsg("GAME_REPLAY_REQ", { room_id: this.currentRoom.id });
  }

  // ---------------- Protocol Message Inbound Handling ----------------
  handleIncomingMessage(msg) {
    const type = msg.type;
    const data = msg.data || {};

    switch (type) {
      case "REGISTER_RESP":
      case "LOGIN_RESP":
        this.onLoginResp(data);
        break;

      case "RECONNECT_RESP":
        this.onReconnectResp(data);
        break;

      case "LOBBY_LIST_RESP":
        this.onLobbyListResp(data);
        break;

      case "CREATE_ROOM_RESP":
      case "JOIN_ROOM_RESP":
        this.onJoinRoomResp(data);
        break;

      case "LEAVE_ROOM_RESP":
        this.onLeaveRoomResp(data);
        break;

      // Discord WebRTC Voice Channel
      case "VOICE_JOIN_RESP":
        this.onVoiceJoinResp(data);
        break;

      case "VOICE_LEAVE_RESP":
        this.onVoiceLeaveResp(data);
        break;

      case "VOICE_USER_JOINED":
        this.onVoiceUserJoined(data);
        break;

      case "VOICE_USER_LEFT":
        this.onVoiceUserLeft(data);
        break;

      case "VOICE_SIGNAL":
        this.onVoiceSignal(data);
        break;

      case "VOICE_STATE":
        this.onVoiceState(data);
        break;

      // WeChat World Channel Chat
      case "CHAT_WORLD":
        this.handleIncomingChatMessage({
          ...data,
          isSelf: data.from === this.username
        }, "world");
        break;

      // WeChat Room Group Chat
      case "CHAT_ROOM":
        this.handleIncomingChatMessage({
          ...data,
          isSelf: data.from === this.username
        }, "room");
        break;

      // WeChat Private Whisper
      case "CHAT_PRIVATE":
        const peer = data.from === this.username ? data.to : data.from;
        this.handleIncomingChatMessage({
          ...data,
          isSelf: data.from === this.username
        }, `private:${peer}`);
        break;

      // WeChat Message Recall
      case "CHAT_RECALL":
        this.onMessageRecalled(data);
        break;

      // WeChat Typing Notification
      case "CHAT_TYPING":
        if (this.activeConv.type === "private" && this.activeConv.targetUser === data.from && data.is_typing) {
          this.typingIndicator.style.display = "flex";
          if (this.typingHideTimer) clearTimeout(this.typingHideTimer);
          this.typingHideTimer = setTimeout(() => {
            this.typingIndicator.style.display = "none";
          }, 3000);
        }
        break;

      case "USER_JOINED":
        this.appendSystemNotice(`👋 玩家 [${data.username}] (${data.role === 'spectator' ? '观战' : '选手'}) 加入了房间`);
        if (this.currentRoom && (!data.room_id || data.room_id === this.currentRoom.id)) {
          if (!this.currentRoom.members) this.currentRoom.members = [];
          if (!this.currentRoom.members.includes(data.username)) {
            this.currentRoom.members.push(data.username);
          }
          if (data.role === "spectator") {
            if (!this.currentRoom.spectators) this.currentRoom.spectators = [];
            if (!this.currentRoom.spectators.includes(data.username)) {
              this.currentRoom.spectators.push(data.username);
            }
          } else {
            if (!this.currentRoom.players) this.currentRoom.players = [];
            if (!this.currentRoom.players.includes(data.username)) {
              this.currentRoom.players.push(data.username);
            }
          }
          this.currentRoom.member_count = this.currentRoom.members.length;
          this.currentRoom.player_count = (this.currentRoom.players || []).length;
          this.currentRoom.spectator_count = (this.currentRoom.spectators || []).length;
          this.updateArenaRoomHeader();
        }
        this.sendLobbyList();
        break;

      case "USER_LEFT":
        this.appendSystemNotice(`🚪 玩家 [${data.username}] 离开了房间`);
        if (this.currentRoom && (!data.room_id || data.room_id === this.currentRoom.id)) {
          if (this.currentRoom.members) {
            this.currentRoom.members = this.currentRoom.members.filter(u => u !== data.username);
          }
          if (this.currentRoom.players) {
            this.currentRoom.players = this.currentRoom.players.filter(u => u !== data.username);
          }
          if (this.currentRoom.spectators) {
            this.currentRoom.spectators = this.currentRoom.spectators.filter(u => u !== data.username);
          }
          this.currentRoom.member_count = (this.currentRoom.members || []).length;
          this.currentRoom.player_count = (this.currentRoom.players || []).length;
          this.currentRoom.spectator_count = (this.currentRoom.spectators || []).length;
          this.updateArenaRoomHeader();
        }
        this.sendLobbyList();
        break;

      case "USER_OFFLINE":
        this.appendSystemNotice(`⚠️ 玩家 [${data.username}] 异常离线，服务端保留状态 60 秒...`);
        break;

      case "USER_ONLINE":
        this.appendSystemNotice(`⚡ 玩家 [${data.username}] 成功重连恢复会话！`);
        break;

      case "QUIZ_QUESTION":
        this.onQuizQuestion(data);
        break;

      case "BUZZ_RESULT":
        this.onBuzzResult(data);
        break;

      case "ANSWER_RESULT":
        this.onAnswerResult(data);
        break;

      case "GAME_OVER":
        this.onGameOver(data);
        break;

      case "GAME_REPLAY_RESP":
        this.renderReplayHistory(data.replays || []);
        break;

      case "PONG":
        this.onPong();
        break;

      case "SYSTEM_NOTICE":
        this.appendSystemNotice(data.content || data.title || "系统通告");
        this.showToast(data.content || data.title, "warning");
        break;

      // Profile & Social Extensions
      case "PROFILE_GET_RESP":
        this.onProfileGetResp(data);
        break;

      case "PROFILE_UPDATE_RESP":
        this.onProfileUpdateResp(data);
        break;

      case "FRIEND_LIST_RESP":
        this.onFriendListResp(data);
        break;

      case "FRIEND_REQUEST_RESP":
        this.onFriendRequestResp(data);
        break;

      case "FRIEND_REQUEST_NOTIFY":
        this.onFriendRequestNotify(data);
        break;

      case "FRIEND_RESPOND_RESP":
        this.onFriendRespondResp(data);
        break;

      case "FRIEND_DELETE_RESP":
        this.onFriendDeleteResp(data);
        break;

      case "FRIEND_BLOCK_RESP":
        this.onFriendBlockResp(data);
        break;

      case "FRIEND_UNBLOCK_RESP":
        this.onFriendUnblockResp(data);
        break;

      case "FRIEND_REMARK_RESP":
        this.onFriendRemarkResp(data);
        break;

      case "ROOM_INVITE_RESP":
        this.onRoomInviteResp(data);
        break;

      case "ROOM_INVITE_NOTIFY":
        this.onRoomInviteNotify(data);
        break;

      case "USER_STATUS_CHANGE":
        this.onUserStatusChange(data);
        break;

      case "CHAT_HISTORY_RESP":
        this.onChatHistoryResp(data);
        break;

      case "ADMIN_ACTION_RESP":
        this.onAdminActionResp(data);
        break;

      case "ERROR":
        const errCode = data.code || 400;
        let errMsg = data.message || '未知错误';

        // 统一社交关系反馈提示
        if (errMsg && (errMsg.includes("对方已经是你的好友") || errMsg.includes("已经是好友") || (errMsg.includes("好友") && errMsg.includes("已经")))) {
          this.showToast("对方已经是你的好友", "warning");
          break;
        }

        if (errMsg && (errMsg.includes("已发送过申请") || errMsg.includes("已发送过好友申请") || errMsg.includes("重复申请") || (errMsg.includes("已发送") && errMsg.includes("申请")))) {
          this.showToast("已发送过申请", "warning");
          break;
        }

        if (errMsg && (errMsg.includes("换一个昵称") || errMsg.includes("好友") || errMsg.includes("防打扰") || errMsg.includes("拉黑") || errMsg.includes("主页") || errMsg.includes("玩家") || errMsg.includes("发信人") || errMsg.includes("上限"))) {
          this.showToast(errMsg, "warning");
          break;
        }

        if (errMsg && (
          errMsg.includes("密码") ||
          errMsg.includes("Cloudflare") ||
          errMsg.includes("人机") ||
          errMsg.includes("注册") ||
          errMsg.includes("未通过") ||
          errMsg.includes("已被占用") ||
          errMsg.includes("尚未注册") ||
          errMsg.includes("already taken") ||
          errMsg.includes("grace period") ||
          errMsg.includes("Turnstile") ||
          errMsg.includes("Username") ||
          errMsg.includes("Password")
        )) {
          this.showToast(`[错误 ${errCode}] ${errMsg}`, "error");
          this.token = null;
          localStorage.removeItem("arenax_token");
          localStorage.removeItem("arenax_has_logged_in");
          this.hasLoggedIn = false;
          setTimeout(() => {
            window.location.replace("/?mode=login&redirect=/arena");
          }, 800);
          break;
        }

        if (errCode === 401 || (errMsg && (errMsg.includes("Session not found") || errMsg.includes("please LOGIN first")))) {
          console.warn("[ArenaX Auth] 检测到会话过期或未鉴权，自动重置 Token 并发起登录:", errMsg);
          this.token = null;
          localStorage.removeItem("arenax_token");
          this.sessionTokenVal.textContent = "自动登录中...";
          this.showToast("会话已过期，已为您自动重新登录", "info");

          if (this.isConnected && this.ws && this.ws.readyState === WebSocket.OPEN) {
            this.sendLogin();
          }
          break;
        }

        this.showToast(`[错误 ${errCode}] ${errMsg}`, "error");
        break;

      default:
        console.log("Unhandled message type:", type, data);
    }
  }

  onLoginResp(data) {
    if (data.session_id) {
      this.token = data.session_id;
      localStorage.setItem("arenax_token", this.token);
      this.sessionTokenVal.textContent = this.token.substring(0, 10) + "...";
      this.sessionTokenVal.style.color = "#10b981";
      const actionName = this.authMode === "register" ? "注册并登录" : "登录";
      this.showToast(`欢迎进入 ArenaX！已成功${actionName} (Session: ${this.token.substring(0, 8)})`, "success");
    }
    if (data.avatar) {
      this.avatar = data.avatar;
      localStorage.setItem("arenax_avatar", this.avatar);
      this.updateProfileUI();
    }
    this.startPingLoop();
    this.sendLobbyList();
    this.fetchFriendList();
  }

  onReconnectResp(data) {
    this.token = data.session_id || this.token;
    localStorage.setItem("arenax_token", this.token);
    this.sessionTokenVal.textContent = this.token.substring(0, 10) + "...";
      this.sessionTokenVal.style.color = "#10b981";
    this.showToast(`会话无缝恢复成功！角色: ${data.role || 'player'}`, "success");

    if (data.current_room) {
      this.currentRoom = {
        id: data.current_room.room_id,
        name: data.current_room.name,
        host: data.current_room.host,
        members: data.current_room.members || []
      };
      this.updateArenaRoomHeader();
      this.roomSessionTitle.textContent = `群聊: ${data.current_room.name}`;
    } else {
      this.currentRoom = null;
      this.roomSessionTitle.textContent = "房间群聊 (未加入)";
      this.updateArenaRoomHeader();
      this.resetQuizStage();
      if (this.activeConv.type === "room") {
        this.switchConversation("world");
      }
    }
    this.startPingLoop();
    this.sendLobbyList();
    this.fetchFriendList();
  }

  onLobbyListResp(data) {
    const rooms = data.rooms || [];
    const rawUsers = data.online_users || data.users || [];
    const users = rawUsers.map(u => typeof u === "string" ? { username: u, role: "player" } : u);

    this.onlineUsers = users;
    this.statOnlineUsers.textContent = users.length;
    this.statRoomsCount.textContent = rooms.length;
    this.onlineBadge.textContent = `${users.length} 人`;
    this.wechatOnlineCount.textContent = `${users.length} 人`;

    // 同步当前所在房间数据，或若已解散则安全对齐
    if (this.currentRoom) {
      const match = rooms.find(r => (r.room_id || r.id) === this.currentRoom.id);
      if (!match) {
        this.currentRoom = null;
        this.roomSessionTitle.textContent = "房间群聊 (未加入)";
        this.updateArenaRoomHeader();
        this.resetQuizStage();
        if (this.activeConv.type === "room") {
          this.switchConversation("world");
        }
      } else {
        // 同步更新当前房间的人员列表与元数据
        this.currentRoom.name = match.name || this.currentRoom.name;
        this.currentRoom.host = match.host || match.owner || this.currentRoom.host;
        if (Array.isArray(match.players)) this.currentRoom.players = [...match.players];
        if (Array.isArray(match.spectators)) this.currentRoom.spectators = [...match.spectators];
        if (Array.isArray(match.members)) {
          this.currentRoom.members = [...match.members];
        } else {
          this.currentRoom.members = [...(this.currentRoom.players || []), ...(this.currentRoom.spectators || [])];
        }
        this.currentRoom.player_count = match.player_count !== undefined ? match.player_count : (this.currentRoom.players ? this.currentRoom.players.length : 0);
        this.currentRoom.spectator_count = match.spectator_count !== undefined ? match.spectator_count : (this.currentRoom.spectators ? this.currentRoom.spectators.length : 0);
        this.currentRoom.member_count = match.member_count !== undefined ? match.member_count : (this.currentRoom.members ? this.currentRoom.members.length : 0);
        this.updateArenaRoomHeader();
      }
    }

    this.renderRoomList(rooms);
    this.renderUserList(users);
    this.renderWechatContacts(users);
  }

  onJoinRoomResp(data) {
    const r = data.room || data;
    const players = Array.isArray(r.players) ? [...r.players] : [];
    const spectators = Array.isArray(r.spectators) ? [...r.spectators] : [];
    let members = Array.isArray(r.members) && r.members.length > 0 ? [...r.members] : [...players, ...spectators];
    if (members.length === 0 && this.username) {
      members = [this.username];
    }
    if (players.length === 0 && this.username && (data.role || this.role) !== "spectator") {
      players.push(this.username);
    }
    this.currentRoom = {
      id: r.room_id || r.id,
      name: r.name,
      host: r.host || r.owner,
      players: players,
      spectators: spectators,
      members: members,
      player_count: r.player_count !== undefined ? r.player_count : players.length,
      spectator_count: r.spectator_count !== undefined ? r.spectator_count : spectators.length,
      member_count: r.member_count !== undefined ? r.member_count : members.length
    };
    this.role = data.role || this.role;
    this.currentRoleBadge.textContent = this.role === "spectator" ? "观战" : "选手";
    this.currentRoleBadge.className = `role-badge ${this.role === "spectator" ? "role-spectator" : "role-player"}`;

    this.updateArenaRoomHeader();
    this.updateVoiceDockUI();
    this.showToast(`成功进入群聊房间: ${r.name}`, "success");
    this.sendLobbyList();

    // Auto switch to room conversation if in chat mode
    this.roomSessionTitle.textContent = `群聊: ${r.name}`;
    if (this.currentViewMode === "chat") {
      this.switchConversation("room");
    }
  }

  onLeaveRoomResp(data) {
    if (this.voiceConnected) {
      this.handleLeaveVoice(true);
    }
    this.currentRoom = null;
    this.roomSessionTitle.textContent = "房间群聊 (未加入)";
    this.updateArenaRoomHeader();
    this.updateVoiceDockUI();
    this.renderVoiceMembersGrid();
    this.showToast("已退出房间返回世界大厅", "info");
    this.sendLobbyList();

    if (this.activeConv.type === "room") {
      this.switchConversation("world");
    }
  }

  updateArenaRoomHeader() {
    if (this.currentRoom) {
      this.arenaRoomBadge.textContent = `房间 #${this.currentRoom.id}`;
      if (this.btnCopyRoomId) {
        this.btnCopyRoomId.style.display = "inline-flex";
        this.btnCopyRoomId.textContent = `📋 复制房号 #${this.currentRoom.id}`;
      }
      this.arenaRoomTitle.textContent = this.currentRoom.name;
      this.statCurrentChannel.textContent = this.currentRoom.name;
      this.btnLeaveRoom.disabled = false;
      this.btnStartGame.disabled = this.role === "spectator";
      if (this.qadminCurrentRoomLbl) {
        this.qadminCurrentRoomLbl.textContent = `房间 #${this.currentRoom.id} (${this.currentRoom.name})`;
      }
      if (this.btnQadminDisbandRoom) {
        this.btnQadminDisbandRoom.disabled = false;
      }
    } else {
      this.arenaRoomBadge.textContent = "世界大厅";
      if (this.btnCopyRoomId) {
        this.btnCopyRoomId.style.display = "none";
      }
      this.arenaRoomTitle.textContent = "未加入比赛房间";
      this.statCurrentChannel.textContent = "世界大厅";
      this.btnLeaveRoom.disabled = true;
      this.btnStartGame.disabled = true;
      this.resetQuizStage();
      if (this.qadminCurrentRoomLbl) {
        this.qadminCurrentRoomLbl.textContent = "世界大厅 (未在房间)";
      }
      if (this.btnQadminDisbandRoom) {
        this.btnQadminDisbandRoom.disabled = true;
      }
    }
  }

  // ---------------- Quiz Arena Lifecycle ----------------
  onQuizQuestion(data) {
    this.activeQuestion = data;
    this.buzzWinner = null;
    const curRound = Number(data.round) || (data.round_idx !== undefined ? Number(data.round_idx) + 1 : 1);
    const totalRounds = Number(data.total_rounds) || 6;
    this.lblRoundPill.textContent = `第 ${curRound} / ${totalRounds} 轮`;
    this.lblCategoryPill.textContent = data.category || "计算机网络核心题库";
    this.lblQuestionText.textContent = data.question || "题目加载中...";

    const opts = data.options || [];
    if (Array.isArray(opts)) {
      opts.forEach((item, idx) => {
        const letters = ["A", "B", "C", "D"];
        const defaultLetter = letters[idx] || "A";
        const m = String(item).match(/^([A-D])[\.、:\s]*(.*)$/i);
        const letter = m ? m[1].toUpperCase() : defaultLetter;
        const text = m ? m[2] : item;
        const el = document.getElementById("optText" + letter);
        if (el) el.textContent = text || item;
      });
    } else if (typeof opts === "object") {
      ["A", "B", "C", "D"].forEach(letter => {
        const el = document.getElementById("optText" + letter);
        if (el) el.textContent = opts[letter] || "-";
      });
    }

    this.resetOptionButtons();
    this.setOptionButtonsDisabled(true);

    if (this.role === "player") {
      this.btnGiantBuzz.disabled = false;
      this.buzzSubText.textContent = "⚡ 手速竞争！抢夺独占作答权";
    } else {
      this.btnGiantBuzz.disabled = true;
      this.buzzSubText.textContent = "👁️ 观战视角 (无抢答权)";
    }

    this.buzzLockBanner.className = "buzz-lock-banner";
    this.buzzLockText.textContent = "抢答开启中，各就各位！";

    const timeoutSec = Math.max(1, parseInt(data.time_limit_sec || data.time_limit || 15, 10));
    this.startCountdown(timeoutSec, () => {
      this.buzzLockText.textContent = "本轮抢答超时，无人作答";
      this.btnGiantBuzz.disabled = true;
    });

    // Auto switch to split or arena mode to observe quiz question
    if (this.currentViewMode === "chat") {
      const qSnippet = (data.question || "").substring(0, 24);
      this.showToast(`🔥 新题目发布: ${qSnippet}... (点击顶部切换到竞技场作答)`, "info");
    }
  }

  onBuzzResult(data) {
    this.stopCountdown();
    const winner = data.winner || data.buzzed_by || "未知选手";
    this.buzzWinner = winner;
    this.btnGiantBuzz.disabled = true;

    if (winner === this.username) {
      this.playSuccessSound();
      this.buzzLockBanner.className = "buzz-lock-banner success";
      this.buzzLockText.textContent = `🎉 恭喜你抢到答题权！请在 10 秒内点击正确选项：`;
      this.buzzSubText.textContent = "✅ 作答权已锁定于你";
      this.setOptionButtonsDisabled(false);
      const ansLimit = Math.max(1, parseInt(data.answer_time_limit || 10, 10));
      this.startCountdown(ansLimit, () => {
        this.setOptionButtonsDisabled(true);
        this.buzzLockText.textContent = "作答超时，扣除积分";
      });
    } else {
      this.playBuzzSound();
      this.buzzLockBanner.className = "buzz-lock-banner claimed";
      this.buzzLockText.textContent = `🔒 抢答权被选手 [${winner}] 抢先锁定！正在等待其作答...`;
      this.buzzSubText.textContent = `抢答失败 (延迟劣势: +${data.delta_ms || 12}ms)`;
      this.setOptionButtonsDisabled(true);
    }
  }

  onAnswerResult(data) {
    this.stopCountdown();
    this.timerInnerVal.textContent = "结算";
    this.lblTimerCount.textContent = "结算中";
    this.setOptionButtonsDisabled(true);
    const correctOpt = data.correct_answer || "-";
    const isCorrect = !!data.is_correct;
    const answerer = data.answerer || data.buzzed_by || "选手";
    const userAns = data.user_answer || data.submitted_answer || data.submitted || "-";

    this.optionBtns.forEach(btn => {
      const opt = btn.dataset.opt;
      if (opt === correctOpt) {
        btn.classList.add("correct");
      } else if (opt === userAns) {
        btn.classList.add("wrong");
      }
    });

    if (answerer === this.username) {
      if (isCorrect) {
        this.playSuccessSound();
        this.buzzLockBanner.className = "buzz-lock-banner success";
        this.buzzLockText.textContent = `✓ 恭喜答对！积分 +${data.score_delta || 10} 分！`;
      } else {
        this.playErrorSound();
        this.buzzLockBanner.className = "buzz-lock-banner";
        this.buzzLockText.textContent = `✗ 抱歉答错！正确答案是 [${correctOpt}]，积分 ${data.score_delta || -5} 分`;
      }
    } else {
      this.buzzLockText.textContent = `选手 [${answerer}] 作答 [${userAns}] ${isCorrect ? '✓ 正确' : '✗ 错误'}！正确选项: [${correctOpt}]`;
    }

    if (data.scores) {
      this.renderLeaderboard(data.scores);
      const myItem = data.scores.find(s => s.username === this.username);
      if (myItem) {
        this.myScore = myItem.score;
        this.statMyScore.textContent = `${this.myScore} 分`;
      }
    }
  }

  onGameOver(data) {
    this.stopCountdown();
    this.timerInnerVal.textContent = "完赛";
    this.lblTimerCount.textContent = "比赛结束";
    this.btnGiantBuzz.disabled = true;
    this.setOptionButtonsDisabled(true);
    this.buzzLockText.textContent = `🏆 本场比赛结束！优胜者: ${data.champion || '全员参与'}`;
    this.showToast(`比赛终局！第一名: ${data.champion || '全员参与'}，全场掌声！`, "success");
    if (data.final_scores || data.final_scoreboard) {
      this.renderLeaderboard(data.final_scores || data.final_scoreboard);
    }
  }

  resetQuizStage() {
    this.stopCountdown();
    this.lblRoundPill.textContent = "等待开启";
    this.lblQuestionText.textContent = "请房主点击「发起抢答竞赛」，题目将在所有房间成员端同步揭晓。";
    this.btnGiantBuzz.disabled = true;
    this.buzzSubText.textContent = "等待题目公布";
    this.buzzLockBanner.className = "buzz-lock-banner";
    this.buzzLockText.textContent = "抢答未开启";
    this.timerInnerVal.textContent = "待机";
    this.lblTimerCount.textContent = "待机中";
    this.timerProgressCircle.style.strokeDashoffset = 0;
    this.timerProgressCircle.style.stroke = "var(--primary-cyan)";
    this.resetOptionButtons();
    this.setOptionButtonsDisabled(true);
  }

  resetOptionButtons() {
    this.optionBtns.forEach(btn => {
      btn.classList.remove("correct", "wrong");
    });
  }

  setOptionButtonsDisabled(disabled) {
    this.optionBtns.forEach(btn => btn.disabled = disabled);
  }

  startCountdown(seconds, onTimeout) {
    this.stopCountdown();
    const sec = Math.max(1, parseInt(seconds, 10) || 15);
    this.timerTotalSec = sec;
    this.timerRemainSec = sec;
    const perimeter = 264;

    const updateRing = () => {
      this.timerInnerVal.textContent = `${this.timerRemainSec}s`;
      this.lblTimerCount.textContent = `${this.timerRemainSec}s`;
      const ratio = this.timerRemainSec / this.timerTotalSec;
      const offset = perimeter * (1 - ratio);
      this.timerProgressCircle.style.strokeDashoffset = isNaN(offset) ? 0 : offset;

      if (this.timerRemainSec <= 3) {
        this.timerProgressCircle.style.stroke = "var(--accent-rose)";
      } else if (this.timerRemainSec <= 7) {
        this.timerProgressCircle.style.stroke = "var(--accent-amber)";
      } else {
        this.timerProgressCircle.style.stroke = "var(--primary-cyan)";
      }
    };

    updateRing();

    this.timerInterval = setInterval(() => {
      this.timerRemainSec--;
      if (this.timerRemainSec <= 0) {
        this.stopCountdown();
        this.timerInnerVal.textContent = "0s";
        this.lblTimerCount.textContent = "0s";
        this.timerProgressCircle.style.strokeDashoffset = perimeter;
        if (onTimeout) onTimeout();
      } else {
        updateRing();
      }
    }, 1000);
  }

  stopCountdown() {
    if (this.timerInterval) {
      clearInterval(this.timerInterval);
      this.timerInterval = null;
    }
  }

  // ---------------- UI Renders (Rooms, Users, WeChat Contacts) ----------------
  renderRoomList(rooms) {
    this.roomListContainer.innerHTML = "";
    if (!rooms || rooms.length === 0) {
      this.roomListContainer.innerHTML = `<div class="empty-state"><span>暂无活跃房间，输入上方房间号或点击新建即可对局！</span></div>`;
      return;
    }

    rooms.forEach(r => {
      const card = document.createElement("div");
      card.className = `room-card ${this.currentRoom && this.currentRoom.id === r.room_id ? "active" : ""}`;
      const isPlaying = r.state && r.state !== "IDLE";

      card.innerHTML = `
        <div class="room-card-head">
          <div style="display: flex; align-items: center; gap: 6px; overflow: hidden;">
            <span class="room-name-label" title="${r.name}">${r.name}</span>
            <span class="room-id-pill" title="点击复制房间号" data-room-id="${r.room_id}">#${r.room_id}</span>
          </div>
          <span class="room-state-pill ${isPlaying ? 'state-playing' : 'state-idle'}">
            ${isPlaying ? '🔥 竞答中' : '⏳ 等待中'}
          </span>
        </div>
        <div class="room-card-body">
          <div style="display:flex; align-items:center; gap:6px;">
            <span>👥 ${r.user_count || 1} / ${r.max_players || 8} 人</span>
            ${r.voice_count && r.voice_count > 0 ? `<span class="badge" style="background:rgba(35,165,90,0.2);color:#23a55a;border:1px solid rgba(35,165,90,0.4);font-size:10px;padding:2px 6px;border-radius:10px;display:inline-flex;align-items:center;gap:3px;"><span style="display:inline-block;width:6px;height:6px;background:#23a55a;border-radius:50%;box-shadow:0 0 6px #23a55a;"></span>🎙️ ${r.voice_count}在麦</span>` : ''}
          </div>
          <div class="room-btn-group">
            <button class="btn btn-xs btn-primary btn-join-player" title="作为答题选手加入">选手</button>
            <button class="btn btn-xs btn-outline btn-join-spectator" title="作为观战视角加入">观战</button>
          </div>
        </div>
      `;

      const pill = card.querySelector(".room-id-pill");
      if (pill) {
        pill.addEventListener("click", (e) => {
          e.stopPropagation();
          navigator.clipboard?.writeText(r.room_id);
          this.showToast(`已复制房间号 #${r.room_id}！好友输入此号即可直连！`, "success");
        });
      }

      card.querySelector(".btn-join-player").addEventListener("click", (e) => {
        e.stopPropagation();
        this.handleJoinRoom(r.room_id, "player");
      });
      card.querySelector(".btn-join-spectator").addEventListener("click", (e) => {
        e.stopPropagation();
        this.handleJoinRoom(r.room_id, "spectator");
      });

      this.roomListContainer.appendChild(card);
    });
  }

  renderUserList(users) {
    this.userListContainer.innerHTML = "";
    if (!users || users.length === 0) {
      this.userListContainer.innerHTML = `<div class="empty-state"><span>无其他在线玩家</span></div>`;
      return;
    }

    users.forEach(u => {
      const item = document.createElement("div");
      item.className = "user-item";
      item.innerHTML = `
        <div class="user-item-left clickable-user" style="cursor:pointer;" title="点击查看个人主页">
          <span class="user-dot"></span>
          <span>${this.escapeHtml(u.username)}</span>
          ${u.role === 'spectator' ? '<span class="badge">观战</span>' : ''}
        </div>
        <div style="display:flex; gap:4px; align-items:center;">
          <button class="btn-xs btn-text btn-whisper-user" title="发起私信">微信私聊</button>
          <button class="btn-xs btn-text text-cyan btn-quick-mod-user" title="快捷管理与互动 (免进中控)">⚡ 操作</button>
        </div>
      `;

      item.querySelector(".user-item-left").addEventListener("click", () => {
        this.openUserProfile(u.username);
      });

      item.querySelector(".btn-whisper-user").addEventListener("click", () => {
        this.switchConversation("private", u.username);
        if (this.currentViewMode !== "chat") {
          this.applyViewMode("chat");
        }
      });

      item.querySelector(".btn-quick-mod-user").addEventListener("click", (e) => {
        e.stopPropagation();
        this.openUserContextMenu(e, u.username, u.role);
      });

      this.userListContainer.appendChild(item);
    });
  }

  renderWechatContacts(users) {
    this.wechatContactsList.innerHTML = "";
    const otherUsers = users.filter(u => u.username !== this.username);
    if (!otherUsers || otherUsers.length === 0) {
      this.wechatContactsList.innerHTML = `<div class="empty-contacts">暂无其他在线好友</div>`;
      return;
    }

    otherUsers.forEach(u => {
      const item = document.createElement("div");
      const isSelected = this.activeConv.type === "private" && this.activeConv.targetUser === u.username;
      item.className = `session-item contact-item ${isSelected ? 'active' : ''}`;
      item.dataset.username = u.username;

      const unread = this.convUnread[`private:${u.username}`] || 0;

      item.innerHTML = `
        <div class="session-avatar">
          <span>👤</span>
          <span class="contact-status-dot"></span>
        </div>
        <div class="session-info">
          <div class="session-top">
            <span class="session-name">${this.escapeHtml(u.username)}</span>
            <span class="session-time" id="time-user-${u.username}">--</span>
          </div>
          <div class="session-bottom">
            <span class="session-preview" id="preview-user-${u.username}">点击开始私聊对白...</span>
            <span class="session-badge" id="unread-user-${u.username}" style="display:${unread > 0 ? 'flex' : 'none'}">${unread}</span>
          </div>
        </div>
      `;

      item.addEventListener("click", () => {
        this.switchConversation("private", u.username);
      });

      this.wechatContactsList.appendChild(item);
    });
  }

  renderLeaderboard(scores) {
    this.leaderboardContainer.innerHTML = "";
    if (!scores || scores.length === 0) {
      this.leaderboardContainer.innerHTML = `<div class="empty-state"><span>暂无积分记录</span></div>`;
      return;
    }

    scores.forEach((s, idx) => {
      const item = document.createElement("div");
      const rank = s.rank || (idx + 1);
      item.className = `leaderboard-item rank-${rank <= 3 ? rank : 'other'}`;
      const rankIcon = rank === 1 ? "🥇" : (rank === 2 ? "🥈" : (rank === 3 ? "🥉" : `#${rank}`));

      item.innerHTML = `
        <div class="lb-left">
          <span class="lb-rank">${rankIcon}</span>
          <span class="lb-name clickable-user" style="cursor:pointer;" title="点击查看个人主页">${s.username}</span>
        </div>
        <span class="lb-score">${s.score} 分</span>
      `;
      const nameEl = item.querySelector(".lb-name");
      if (nameEl) {
        nameEl.addEventListener("click", () => this.openUserProfile(s.username));
      }
      this.leaderboardContainer.appendChild(item);
    });
  }

  renderReplayHistory(replays) {
    this.replayContainer.innerHTML = "";
    if (!replays || replays.length === 0) {
      this.replayContainer.innerHTML = `<div class="empty-state"><span>未查询到对局回放</span></div>`;
      return;
    }

    replays.forEach(r => {
      const card = document.createElement("div");
      card.className = "replay-card";
      const isOk = r.is_correct;
      card.innerHTML = `
        <div class="replay-header">
          <span>第 ${r.round_idx + 1} 轮</span>
          <span class="${isOk ? 'replay-result-ok' : 'replay-result-err'}">
            ${isOk ? '✓ 作答正确' : '✗ 作答错误'}
          </span>
        </div>
        <div>题目: ${r.question ? r.question.substring(0, 30) + '...' : '题目'}</div>
        <div style="color:var(--text-dim)">
          抢答者: <b style="color:var(--text-main)">${r.buzzed_by || '无'}</b> | 提交: [${r.answer || '-'}] | 得分: ${r.delta || 0}
        </div>
      `;
      this.replayContainer.appendChild(card);
    });
    this.showToast("已拉取并同步最新历史对局复盘记录", "info");
  }

  appendSystemNotice(text) {
    const msg = document.createElement("div");
    msg.className = "chat-msg system";
    msg.innerHTML = `<div class="chat-bubble">🤖 ${this.escapeHtml(text)}</div>`;
    this.chatScroll.appendChild(msg);
    this.chatScroll.scrollTop = this.chatScroll.scrollHeight;
  }

  escapeHtml(str) {
    return (str || "").replace(/[&<>'"]/g,
      tag => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;' }[tag] || tag)
    );
  }

  // ---------------- Latency Ping Loop ----------------
  startPingLoop() {
    this.stopPingLoop();
    this.pingInterval = setInterval(() => {
      if (this.isConnected) {
        this.pingStartTime = performance.now();
        this.sendMsg("PING");
      }
    }, 5000);
  }

  stopPingLoop() {
    if (this.pingInterval) {
      clearInterval(this.pingInterval);
      this.pingInterval = null;
    }
  }

  onPong() {
    if (this.pingStartTime > 0) {
      this.rttMs = Math.round((performance.now() - this.pingStartTime) * 10) / 10;
      this.latencyBadge.textContent = `${this.rttMs} ms`;
      this.statPingRtt.textContent = `${this.rttMs} ms`;
    }
  }

  // ---------------- AI Bot REST Integration ----------------
  async spawnBots() {
    const count = parseInt(this.botCountSelect.value, 10);
    const mode = this.botModeSelect.value;
    const roomId = this.currentRoom ? this.currentRoom.id : null;

    try {
      this.showToast(`正在注入 ${count} 个 ${mode} 机器人...`, "info");
      const res = await fetch("/api/bots/spawn", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ count: count, mode: mode, room_id: roomId })
      });
      const data = await res.json();
      this.showToast(data.message, "success");
      setTimeout(() => this.sendLobbyList(), 1000);
    } catch (e) {
      this.showToast(`派生机器人失败: ${e.message}`, "error");
    }
  }

  async stopBots() {
    try {
      const res = await fetch("/api/bots/stop", { method: "POST" });
      const data = await res.json();
      this.showToast(data.message, "info");
      setTimeout(() => this.sendLobbyList(), 1000);
    } catch (e) {
      this.showToast(`停止机器人失败: ${e.message}`, "error");
    }
  }

  // ---------------- Toast Notifications ----------------
  showToast(text, type = "info") {
    const container = document.getElementById("toastContainer");
    if (!container) return;

    const toast = document.createElement("div");
    toast.className = `toast ${type}`;
    const icon = type === "success" ? "✓" : (type === "error" ? "✗" : (type === "warning" ? "⚠️" : "ℹ"));
    toast.innerHTML = `<span>${icon}</span><span>${this.escapeHtml(text)}</span>`;

    container.appendChild(toast);
    setTimeout(() => {
      toast.style.opacity = "0";
      toast.style.transform = "translateY(12px)";
      toast.style.transition = "all 0.25s ease";
      setTimeout(() => toast.remove(), 250);
    }, 3800);
  }

  // =========================================================================
  // 🛡️ 免进中控 · 极速管理指令与内容安全治理 (In-Situ Admin & Moderation)
  // =========================================================================

  async callAdminApi(endpoint, options = {}) {
    if (!options.headers) options.headers = {};
    if (!options.headers["Content-Type"]) {
      options.headers["Content-Type"] = "application/json";
    }
    if (this.adminToken) {
      options.headers["Authorization"] = `Bearer ${this.adminToken}`;
      options.headers["X-Admin-Token"] = this.adminToken;
    }

    let res = await fetch(endpoint, options);
    if (res.status === 401) {
      // Prompt for password in-situ
      const pwd = await this.promptAdminPassword("此快捷操作需要管理员权限，请输入管理口令：");
      if (!pwd) {
        throw new Error("操作已取消 (未输入管理口令)");
      }
      const ok = await this.loginAdminWithPassword(pwd);
      if (!ok) {
        throw new Error("管理凭证验证失败");
      }
      options.headers["Authorization"] = `Bearer ${this.adminToken}`;
      options.headers["X-Admin-Token"] = this.adminToken;
      res = await fetch(endpoint, options);
    }
    return res;
  }

  async loginAdminWithPassword(pwd) {
    try {
      const res = await fetch("/api/admin/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ password: pwd })
      });
      const data = await res.json();
      if (res.ok && data.token) {
        this.adminToken = data.token;
        localStorage.setItem("arenax_admin_token", data.token);
        sessionStorage.setItem("arenax_admin_token", data.token);
        this.updateQuickAdminAuthBadge();
        this.showToast("🎉 管理特权已激活！可在任意界面直接操作", "success");
        return true;
      } else {
        this.showToast(data.detail || "口令错误，鉴权失败", "error");
        return false;
      }
    } catch (e) {
      this.showToast("登录网络异常: " + e.message, "error");
      return false;
    }
  }

  promptAdminPassword(promptText = "") {
    return new Promise((resolve) => {
      if (!this.modalQuickAuth) {
        const pwd = prompt(promptText || "请输入管理员口令：");
        return resolve(pwd);
      }
      this.quickAuthPromptText.textContent = promptText || "此快捷操作需要管理员凭证，请输入管理口令：";
      this.inputQuickAuthPassword.value = "";
      this.quickAuthAlert.style.display = "none";
      this.modalQuickAuth.style.display = "flex";
      setTimeout(() => this.inputQuickAuthPassword.focus(), 100);

      const cleanup = () => {
        this.modalQuickAuth.style.display = "none";
        this.btnSubmitQuickAuth.onclick = null;
        this.btnCancelQuickAuth.onclick = null;
        this.btnCloseQuickAuth.onclick = null;
        this.inputQuickAuthPassword.onkeydown = null;
      };

      this.btnSubmitQuickAuth.onclick = () => {
        const val = this.inputQuickAuthPassword.value.trim();
        cleanup();
        resolve(val);
      };
      this.btnCancelQuickAuth.onclick = () => {
        cleanup();
        resolve(null);
      };
      this.btnCloseQuickAuth.onclick = () => {
        cleanup();
        resolve(null);
      };
      this.inputQuickAuthPassword.onkeydown = (e) => {
        if (e.key === "Enter") {
          const val = this.inputQuickAuthPassword.value.trim();
          cleanup();
          resolve(val);
        } else if (e.key === "Escape") {
          cleanup();
          resolve(null);
        }
      };
    });
  }

  updateQuickAdminAuthBadge() {
    if (!this.qadminAuthBadge) return;
    if (this.adminToken) {
      this.qadminAuthBadge.textContent = "🟢 特权已激活";
      this.qadminAuthBadge.className = "badge badge-xs badge-success";
      if (this.btnQuickAuthToggle) this.btnQuickAuthToggle.textContent = "🔒 注销管理特权";
    } else {
      this.qadminAuthBadge.textContent = "普通模式";
      this.qadminAuthBadge.className = "badge badge-xs badge-outline";
      if (this.btnQuickAuthToggle) this.btnQuickAuthToggle.textContent = "🔑 管理特权激活";
    }
  }

  // ---------------- In-Situ User Context Menu ----------------
  openUserContextMenu(e, targetUsername, targetRole) {
    if (!this.userContextMenu) return;
    this.ctxTargetUser = targetUsername;
    this.ctxTargetRole = targetRole || "player";

    this.ctxUsername.textContent = targetUsername;
    this.ctxRole.textContent = this.ctxTargetRole === "spectator" ? "观战" : "选手";

    if (this.currentRoom && targetUsername !== this.username) {
      this.ctxActionKick.style.display = "block";
    } else {
      this.ctxActionKick.style.display = "none";
    }

    const clientX = e.clientX || (e.target ? e.target.getBoundingClientRect().right : 100);
    const clientY = e.clientY || (e.target ? e.target.getBoundingClientRect().bottom : 100);

    const menuWidth = 260;
    const menuHeight = 290;
    const posX = Math.min(window.innerWidth - menuWidth - 12, Math.max(12, clientX - 20));
    const posY = Math.min(window.innerHeight - menuHeight - 12, Math.max(12, clientY + 6));

    this.userContextMenu.style.left = `${posX}px`;
    this.userContextMenu.style.top = `${posY}px`;
    this.userContextMenu.style.display = "block";
  }

  closeUserContextMenu() {
    if (this.userContextMenu) {
      this.userContextMenu.style.display = "none";
    }
  }

  // ---------------- Quick Action Implementations (No Admin Panel Needed) ----------------
  async quickMuteUser(username, durationSec) {
    if (!username) {
      this.showToast("用户名不能为空", "warning");
      return;
    }
    try {
      const res = await this.callAdminApi("/api/admin/users/mute", {
        method: "POST",
        body: JSON.stringify({ username: username, duration: durationSec })
      });
      const data = await res.json();
      this.showToast(data.message || `用户 [${username}] 已被禁言`, "success");
      this.closeUserContextMenu();
      if (this.fetchMutedUsers) this.fetchMutedUsers();
    } catch (e) {
      this.showToast(`禁言失败: ${e.message}`, "error");
    }
  }

  async quickUnmuteUser(username) {
    if (!username) {
      this.showToast("用户名不能为空", "warning");
      return;
    }
    try {
      const res = await this.callAdminApi("/api/admin/users/unmute", {
        method: "POST",
        body: JSON.stringify({ username: username })
      });
      const data = await res.json();
      this.showToast(data.message || `用户 [${username}] 已解禁`, "success");
      this.closeUserContextMenu();
      if (this.fetchMutedUsers) this.fetchMutedUsers();
    } catch (e) {
      this.showToast(`解禁失败: ${e.message}`, "error");
    }
  }

  async quickKickUser(username) {
    if (!username) return;
    if (!this.currentRoom) {
      this.showToast("当前未在任何房间内", "warning");
      return;
    }
    try {
      const res = await this.callAdminApi("/api/admin/rooms/kick", {
        method: "POST",
        body: JSON.stringify({
          room_id: this.currentRoom.id,
          username: username,
          reason: "快捷管理请离房间"
        })
      });
      const data = await res.json();
      this.showToast(data.message || `已将 [${username}] 请离房间`, "success");
      this.closeUserContextMenu();
      this.sendLobbyList();
    } catch (e) {
      this.showToast(`请离失败: ${e.message}`, "error");
    }
  }

  async quickBroadcast(content) {
    if (!content) {
      this.showToast("广播内容不能为空", "warning");
      return;
    }
    try {
      const res = await this.callAdminApi("/api/admin/broadcast", {
        method: "POST",
        body: JSON.stringify({ content: content, channel: "all" })
      });
      const data = await res.json();
      this.showToast(data.message || "全服广播已发出", "success");
      if (this.qadminBroadcastInput) this.qadminBroadcastInput.value = "";
    } catch (e) {
      this.showToast(`广播发送失败: ${e.message}`, "error");
    }
  }

  async quickDisbandCurrentRoom() {
    if (!this.currentRoom) {
      this.showToast("当前不在任何房间中", "warning");
      return;
    }
    if (!confirm(`确定要强制解散当前房间 [${this.currentRoom.name}] 吗？`)) return;
    try {
      const res = await this.callAdminApi("/api/admin/rooms/disband", {
        method: "POST",
        body: JSON.stringify({
          room_id: this.currentRoom.id,
          reason: "房主/管理员快捷解散"
        })
      });
      const data = await res.json();
      this.showToast(data.message || "房间已解散", "success");
      this.sendLobbyList();
      if (this.quickAdminPopover) this.quickAdminPopover.style.display = "none";
    } catch (e) {
      this.showToast(`解散失败: ${e.message}`, "error");
    }
  }

  // ---------------- Slash Commands Engine ----------------
  async handleSlashCommand(cmdStr) {
    const parts = cmdStr.trim().split(/\s+/);
    const cmd = parts[0].toLowerCase();
    const args = parts.slice(1);

    if (cmd === "/help" || cmd === "/?" || cmd === "/cmd") {
      this.renderLocalSystemBubble(`
        <div style="font-size:0.85rem; line-height:1.6;">
          <strong>⚡ ArenaX 极速斜杠指令集 (无需进入中控)：</strong><br>
          • <code>/mute &lt;用户名&gt; [分钟数]</code> - 快速禁言用户 (默认5分钟，0为永久)<br>
          • <code>/unmute &lt;用户名&gt;</code> - 快速解除禁言<br>
          • <code>/kick &lt;用户名&gt;</code> - 移出当前房间玩家 (房主/管理)<br>
          • <code>/broadcast &lt;内容&gt;</code> 或 <code>/bc &lt;内容&gt;</code> - 发布全服通告<br>
          • <code>/disband</code> - 强制解散当前房间<br>
          • <code>/admin [口令]</code> 或 <code>/login [口令]</code> - 激活管理员特权<br>
          • <code>/logout</code> - 注销管理员特权
        </div>
      `);
      return true;
    }

    if (cmd === "/mute") {
      const target = args[0];
      const durationMin = args[1] !== undefined ? parseInt(args[1], 10) : 5;
      if (!target) {
        this.showToast("用法: /mute <用户名> [分钟数]", "warning");
        return true;
      }
      const durationSec = durationMin === 0 ? 0 : durationMin * 60;
      await this.quickMuteUser(target, durationSec);
      return true;
    }

    if (cmd === "/unmute") {
      const target = args[0];
      if (!target) {
        this.showToast("用法: /unmute <用户名>", "warning");
        return true;
      }
      await this.quickUnmuteUser(target);
      return true;
    }

    if (cmd === "/kick") {
      const target = args[0];
      if (!target) {
        this.showToast("用法: /kick <用户名>", "warning");
        return true;
      }
      await this.quickKickUser(target);
      return true;
    }

    if (cmd === "/bc" || cmd === "/broadcast" || cmd === "/notice") {
      const content = args.join(" ").trim();
      if (!content) {
        this.showToast("用法: /broadcast <公告内容>", "warning");
        return true;
      }
      await this.quickBroadcast(content);
      return true;
    }

    if (cmd === "/disband") {
      await this.quickDisbandCurrentRoom();
      return true;
    }

    if (cmd === "/admin" || cmd === "/login") {
      const pwd = args.join(" ").trim();
      if (pwd) {
        await this.loginAdminWithPassword(pwd);
      } else {
        const p = await this.promptAdminPassword("请输入管理员口令激活特权：");
        if (p) await this.loginAdminWithPassword(p);
      }
      return true;
    }

    if (cmd === "/logout") {
      this.adminToken = "";
      localStorage.removeItem("arenax_admin_token");
      sessionStorage.removeItem("arenax_admin_token");
      this.updateQuickAdminAuthBadge();
      this.showToast("管理员身份已注销", "info");
      return true;
    }

    return false;
  }

  renderLocalSystemBubble(html) {
    const sysMsg = document.createElement("div");
    sysMsg.className = "chat-msg system";
    sysMsg.innerHTML = `<div class="chat-bubble">${html}</div>`;
    this.chatScroll.appendChild(sysMsg);
    this.chatScroll.scrollTop = this.chatScroll.scrollHeight;
  }

  // 1. 房间管理与踢人
  async fetchAdminRooms() {
    try {
      const res = await this.callAdminApi("/api/admin/rooms");
      const data = await res.json();
      const rooms = data.rooms || [];
      this.renderAdminRooms(rooms);
    } catch (e) {
      console.warn("fetchAdminRooms error:", e);
    }
  }

  renderAdminRooms(rooms) {
    if (!this.adminRoomsTbody) return;
    this.adminRoomsCountBadge.textContent = `${rooms.length} 个房间`;

    if (rooms.length === 0) {
      this.adminRoomsTbody.innerHTML = `
        <tr>
          <td colspan="6" class="text-center text-muted py-4">当前暂无活跃房间</td>
        </tr>
      `;
      return;
    }

    this.adminRoomsTbody.innerHTML = rooms.map(r => {
      const allMembers = (r.players || []).concat(r.spectators || []);
      const memberChips = allMembers.map(m => `
        <span class="word-chip" style="font-size:0.75rem; padding: 2px 6px;">
          ${this.escapeHtml(m)}
          <span class="word-chip-del" title="踢出该成员" onclick="window.arenaApp.kickUserAdmin('${r.room_id}', '${m}')">&times;</span>
        </span>
      `).join(" ");

      return `
        <tr>
          <td><code class="text-cyan">${r.room_id}</code></td>
          <td><strong>${this.escapeHtml(r.name)}</strong></td>
          <td><span class="badge badge-sm badge-outline">${this.escapeHtml(r.owner || '无')}</span></td>
          <td>${(r.players || []).length} 选手 / ${(r.spectators || []).length} 观战<br>${memberChips}</td>
          <td><span class="badge ${r.game_state === 'idle' ? 'badge-sm' : 'badge-success'}">${r.game_state || 'idle'}</span></td>
          <td>
            <button class="btn btn-xs btn-outline-danger" onclick="window.arenaApp.disbandRoomAdmin('${r.room_id}')">
              🚪 强制解散
            </button>
          </td>
        </tr>
      `;
    }).join("");
  }

  async disbandRoomAdmin(roomId) {
    if (!confirm(`确定要强制解散房间 [${roomId}] 吗？`)) return;
    try {
      const res = await this.callAdminApi("/api/admin/rooms/disband", {
        method: "POST",
        body: JSON.stringify({ room_id: roomId, reason: "系统管理员强制解散" })
      });
      const data = await res.json();
      this.showToast(data.message || `房间 ${roomId} 已解散`, "success");
      this.fetchAdminRooms();
      this.sendLobbyList();
    } catch (e) {
      this.showToast(`解散失败: ${e.message}`, "error");
    }
  }

  async kickUserAdmin(roomId, username) {
    if (!confirm(`确定要将 [${username}] 踢出房间 [${roomId}] 吗？`)) return;
    try {
      const res = await this.callAdminApi("/api/admin/rooms/kick", {
        method: "POST",
        body: JSON.stringify({ room_id: roomId, username: username, reason: "管理员请离房间" })
      });
      const data = await res.json();
      this.showToast(data.message || `已将 ${username} 移出房间`, "success");
      this.fetchAdminRooms();
    } catch (e) {
      this.showToast(`踢出失败: ${e.message}`, "error");
    }
  }

  // 2. 用户禁言管制
  async fetchMutedUsers() {
    try {
      const res = await this.callAdminApi("/api/admin/users/muted");
      const data = await res.json();
      this.renderMutedUsers(data.muted_users || []);
    } catch (e) {
      console.warn("fetchMutedUsers error:", e);
    }
  }

  renderMutedUsers(mutedUsers) {
    if (!this.adminMutedList) return;
    this.adminMutedCount.textContent = mutedUsers.length;

    if (mutedUsers.length === 0) {
      this.adminMutedList.innerHTML = `<span class="text-muted text-xs">暂无被禁言用户</span>`;
      return;
    }

    this.adminMutedList.innerHTML = mutedUsers.map(u => `
      <span class="muted-chip">
        <span>🔇 ${this.escapeHtml(u.username)}</span>
        <span class="text-xs text-muted">(${Math.round(u.remaining_seconds)}s)</span>
        <span class="muted-chip-unmute" title="立即解禁" onclick="window.arenaApp.unmuteUserAdmin('${u.username}')">&times;</span>
      </span>
    `).join("");
  }

  async muteUserAdmin() {
    const username = this.adminMuteUsername.value.trim();
    const duration = parseInt(this.adminMuteDuration.value, 10);
    if (!username) {
      this.showToast("请输入要禁言的用户名", "warning");
      return;
    }
    await this.quickMuteUser(username, duration);
    this.adminMuteUsername.value = "";
    this.fetchMutedUsers();
  }

  async unmuteUserAdmin(username) {
    const target = username || this.adminMuteUsername.value.trim();
    if (!target) {
      this.showToast("请输入要解禁的用户名", "warning");
      return;
    }
    await this.quickUnmuteUser(target);
    this.fetchMutedUsers();
  }

  // 3. 全服系统广播
  async sendAdminBroadcast() {
    const content = this.adminBroadcastContent.value.trim();
    const channelRadio = document.querySelector('input[name="adminBroadcastChannel"]:checked');
    const channel = channelRadio ? channelRadio.value : "all";

    if (!content) {
      this.showToast("公告内容不能为空", "warning");
      return;
    }

    try {
      const res = await this.callAdminApi("/api/admin/broadcast", {
        method: "POST",
        body: JSON.stringify({ content: content, channel: channel })
      });
      const data = await res.json();
      this.showToast(data.message || "广播发送成功", "success");
      this.adminBroadcastContent.value = "";
    } catch (e) {
      this.showToast(`广播发送失败: ${e.message}`, "error");
    }
  }

  // 4. 敏感词审查策略与沙箱
  async fetchCensorStats() {
    try {
      const res = await this.callAdminApi("/api/admin/censor/stats");
      const data = await res.json();
      const stats = data.stats || {};
      
      const mode = stats.mode || "mask";
      this.adminCurrentModeBadge.textContent = `当前模式: ${mode.toUpperCase()} (${mode === 'mask' ? '掩码替换' : (mode === 'block' ? '直接阻断' : '仅审计记录')})`;
      
      // Update selected card
      document.querySelectorAll(".policy-card").forEach(c => {
        c.classList.toggle("selected", c.dataset.mode === mode);
      });

      this.censorTotalChecked.textContent = stats.total_checked || 0;
      this.censorViolationsDetected.textContent = stats.violations_detected || 0;
      this.censorMaskedCount.textContent = stats.masked_count || 0;
      this.censorBlockedCount.textContent = stats.blocked_count || 0;
      this.adminViolationCountChip.textContent = stats.violations_detected || 0;
      this.adminWordCountChip.textContent = stats.total_words || 0;

      // Update cat counts if available
      if (stats.category_stats) {
        stats.category_stats.forEach(cs => {
          if (cs.id === "politics") {
            const el = document.getElementById("catCountPolitics");
            if (el) el.textContent = cs.count;
          } else if (cs.id === "violence") {
            const el = document.getElementById("catCountViolence");
            if (el) el.textContent = cs.count;
          } else if (cs.id === "pornography") {
            const pel = document.getElementById("catCountPorn");
            if (pel) pel.textContent = cs.count;
          } else if (cs.id === "gambling") {
            const gel = document.getElementById("catCountGambling");
            if (gel) gel.textContent = cs.count;
          } else if (cs.id === "abuse") {
            const ael = document.getElementById("catCountAbuse");
            if (ael) ael.textContent = cs.count;
          } else if (cs.id === "advertisement") {
            const adel = document.getElementById("catCountAd");
            if (adel) adel.textContent = cs.count;
          }
        });
        const allEl = document.getElementById("catCountAll");
        if (allEl) allEl.textContent = stats.total_words || 0;
      }
    } catch (e) {
      console.warn("fetchCensorStats error:", e);
    }
  }

  async setCensorMode(mode) {
    try {
      const res = await this.callAdminApi("/api/admin/censor/mode", {
        method: "POST",
        body: JSON.stringify({ mode: mode })
      });
      const data = await res.json();
      this.showToast(data.message || `策略已更新为 ${mode}`, "success");
      this.fetchCensorStats();
    } catch (e) {
      this.showToast(`切换策略失败: ${e.message}`, "error");
    }
  }

  async runSandboxTest() {
    const text = this.adminSandboxInput.value.trim();
    if (!text) {
      this.showToast("请输入待诊断的测试文本", "warning");
      return;
    }

    try {
      const res = await this.callAdminApi("/api/admin/censor/test", {
        method: "POST",
        body: JSON.stringify({ text: text })
      });
      const data = await res.json();
      const r = data.test_result || {};

      this.sandboxResultBox.style.display = "block";
      this.sandboxLatency.textContent = `${r.elapsed_ms || 0} ms`;
      this.sandboxFilteredText.textContent = r.filtered_text || text;

      // Render hit words
      if (r.hit_words && r.hit_words.length > 0) {
        this.sandboxHitWords.innerHTML = r.hit_words.map(w => `<span class="hit-tag">⚠️ ${this.escapeHtml(w)}</span>`).join(" ");
      } else {
        this.sandboxHitWords.innerHTML = `<span class="text-success text-xs">✓ 未发现敏感词汇 (合规)</span>`;
      }

      // Render categories
      if (r.hit_categories && r.hit_categories.length > 0) {
        this.sandboxHitCategories.innerHTML = r.hit_categories.map(c => `<span class="hit-cat-tag">🏷️ ${this.escapeHtml(c)}</span>`).join(" ");
      } else {
        this.sandboxHitCategories.innerHTML = `<span class="text-muted text-xs">无触发分类</span>`;
      }
    } catch (e) {
      this.showToast(`诊断测试失败: ${e.message}`, "error");
    }
  }

  // 5. 敏感词库管理
  async fetchLexiconWords(category = null) {
    try {
      const url = category ? `/api/admin/censor/words?category=${encodeURIComponent(category)}` : "/api/admin/censor/words";
      const res = await this.callAdminApi(url);
      const data = await res.json();
      this.allLexiconWords = data.words || [];
      this.filterAndRenderLexicon();
    } catch (e) {
      console.warn("fetchLexiconWords error:", e);
    }
  }

  filterAndRenderLexicon() {
    if (!this.lexiconChipsContainer) return;
    const query = (this.adminLexiconSearch.value || "").trim().toLowerCase();
    const selectedCat = this.currentLexiconCat;

    let filtered = this.allLexiconWords;
    if (selectedCat !== "all") {
      filtered = filtered.filter(w => w.category === selectedCat);
    }
    if (query) {
      filtered = filtered.filter(w => w.word.toLowerCase().includes(query));
    }

    if (filtered.length === 0) {
      this.lexiconChipsContainer.innerHTML = `<div class="text-muted text-center py-4 w-100">未检索到匹配的敏感词条</div>`;
      return;
    }

    const catNameMap = {
      politics: "涉政",
      violence: "暴恐",
      pornography: "色情",
      gambling: "赌博",
      abuse: "辱骂",
      advertisement: "广告"
    };

    this.lexiconChipsContainer.innerHTML = filtered.map(w => `
      <span class="word-chip">
        <span class="word-chip-cat cat-tag-${w.category}">${catNameMap[w.category] || w.category}</span>
        <span>${this.escapeHtml(w.word)}</span>
        <span class="word-chip-del" title="删除该词条" onclick="window.arenaApp.deleteLexiconWord('${w.word}')">&times;</span>
      </span>
    `).join("");
  }

  async addLexiconWord() {
    const word = this.adminNewWordInput.value.trim();
    const category = this.adminNewWordCat.value;
    if (!word) {
      this.showToast("请输入新增词条内容", "warning");
      return;
    }

    try {
      const res = await this.callAdminApi("/api/admin/censor/words", {
        method: "POST",
        body: JSON.stringify({ word: word, category: category })
      });
      const data = await res.json();
      this.showToast(data.message || `词条 [${word}] 添加成功`, "success");
      this.adminNewWordInput.value = "";
      this.fetchLexiconWords();
      this.fetchCensorStats();
    } catch (e) {
      this.showToast(`添加词条失败: ${e.message}`, "error");
    }
  }

  async deleteLexiconWord(word) {
    if (!confirm(`确定要从敏感词库中移除词条 [${word}] 吗？`)) return;
    try {
      const res = await this.callAdminApi("/api/admin/censor/words", {
        method: "DELETE",
        body: JSON.stringify({ word: word })
      });
      const data = await res.json();
      this.showToast(data.message || `词条 [${word}] 已移除`, "info");
      this.fetchLexiconWords();
      this.fetchCensorStats();
    } catch (e) {
      this.showToast(`删除词条失败: ${e.message}`, "error");
    }
  }

  // 6. 违规拦截审计流
  async fetchAuditLogs() {
    try {
      const res = await this.callAdminApi("/api/admin/censor/logs?limit=50");
      const data = await res.json();
      this.renderAuditLogs(data.logs || []);
    } catch (e) {
      console.warn("fetchAuditLogs error:", e);
    }
  }

  renderAuditLogs(logs) {
    if (!this.adminAuditTbody) return;

    if (logs.length === 0) {
      this.adminAuditTbody.innerHTML = `
        <tr>
          <td colspan="8" class="text-center text-muted py-4">暂无违规拦截记录</td>
        </tr>
      `;
      return;
    }

    const actionBadgeMap = {
      mask: '<span class="badge badge-warning badge-sm">🟡 掩码脱敏</span>',
      block: '<span class="badge badge-danger badge-sm">🔴 阻断拦截</span>',
      audit: '<span class="badge badge-outline badge-sm">🔵 仅审计放行</span>'
    };

    this.adminAuditTbody.innerHTML = logs.map(l => `
      <tr>
        <td class="text-xs text-muted" style="white-space:nowrap;">${l.time_str || '-'}</td>
        <td><strong>${this.escapeHtml(l.user)}</strong></td>
        <td><code class="text-cyan">${this.escapeHtml(l.channel)}</code></td>
        <td>${(l.hit_words || []).map(w => `<span class="hit-tag">${this.escapeHtml(w)}</span>`).join(" ")}</td>
        <td>${(l.category_names || []).map(c => `<span class="hit-cat-tag">${this.escapeHtml(c)}</span>`).join(" ")}</td>
        <td>${actionBadgeMap[l.action] || l.action}</td>
        <td><span class="text-muted text-xs">${this.escapeHtml(l.original_text)}</span></td>
        <td><span class="filtered-preview text-xs">${this.escapeHtml(l.filtered_text)}</span></td>
      </tr>
    `).join("");
  }

  onAdminActionResp(data) {
    if (data.message) {
      this.showToast(data.message, data.success ? "success" : "warning");
    }
    this.refreshAdminAll();
  }

  // ---------------- Discord Voice Channel Engine (WebRTC Real-time Voice) ----------------
  playDiscordChime(type) {
    if (!this.soundEnabled || !this.voiceConfig.playSounds) return;
    try {
      const AudioContext = window.AudioContext || window.webkitAudioContext;
      if (!this.audioCtx) this.audioCtx = new AudioContext();
      if (this.audioCtx.state === "suspended") this.audioCtx.resume();
      const ctx = this.audioCtx;
      const now = ctx.currentTime;

      if (type === "join") {
        // Discord Connect: 440Hz -> 880Hz ascending chime
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = "sine";
        osc.frequency.setValueAtTime(440, now);
        osc.frequency.exponentialRampToValueAtTime(880, now + 0.18);
        gain.gain.setValueAtTime(0.001, now);
        gain.gain.exponentialRampToValueAtTime(0.2, now + 0.05);
        gain.gain.exponentialRampToValueAtTime(0.001, now + 0.25);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start(now);
        osc.stop(now + 0.25);
      } else if (type === "leave") {
        // Discord Disconnect: 660Hz -> 330Hz descending chime
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = "sine";
        osc.frequency.setValueAtTime(660, now);
        osc.frequency.exponentialRampToValueAtTime(330, now + 0.2);
        gain.gain.setValueAtTime(0.001, now);
        gain.gain.exponentialRampToValueAtTime(0.2, now + 0.05);
        gain.gain.exponentialRampToValueAtTime(0.001, now + 0.25);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start(now);
        osc.stop(now + 0.25);
      } else if (type === "mute") {
        // Discord Mute: 480Hz -> 360Hz
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = "sine";
        osc.frequency.setValueAtTime(480, now);
        osc.frequency.exponentialRampToValueAtTime(360, now + 0.12);
        gain.gain.setValueAtTime(0.18, now);
        gain.gain.exponentialRampToValueAtTime(0.001, now + 0.15);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start(now);
        osc.stop(now + 0.15);
      } else if (type === "unmute") {
        // Discord Unmute: 360Hz -> 480Hz
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = "sine";
        osc.frequency.setValueAtTime(360, now);
        osc.frequency.exponentialRampToValueAtTime(480, now + 0.12);
        gain.gain.setValueAtTime(0.18, now);
        gain.gain.exponentialRampToValueAtTime(0.001, now + 0.15);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start(now);
        osc.stop(now + 0.15);
      } else if (type === "deafen") {
        // Discord Deafen: 450Hz -> 280Hz
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = "triangle";
        osc.frequency.setValueAtTime(450, now);
        osc.frequency.exponentialRampToValueAtTime(280, now + 0.18);
        gain.gain.setValueAtTime(0.2, now);
        gain.gain.exponentialRampToValueAtTime(0.001, now + 0.2);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start(now);
        osc.stop(now + 0.2);
      } else if (type === "undeafen") {
        // Discord Undeafen: 280Hz -> 450Hz
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = "triangle";
        osc.frequency.setValueAtTime(280, now);
        osc.frequency.exponentialRampToValueAtTime(450, now + 0.18);
        gain.gain.setValueAtTime(0.2, now);
        gain.gain.exponentialRampToValueAtTime(0.001, now + 0.2);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start(now);
        osc.stop(now + 0.2);
      }
    } catch (e) {
      console.warn("playDiscordChime error:", e);
    }
  }

  async handleJoinVoice() {
    if (this.voiceConnected) {
      this.handleLeaveVoice();
      return;
    }
    if (!this.currentRoom) {
      this.showToast("⚠️ 请先在大厅加入或创建一个房间，即可加入房间专属连麦频道！", "warning");
      return;
    }

    this.showToast("🎙️ 正在申请麦克风并接入 WebRTC 实时语音信道...", "info");

    try {
      this.voiceLocalStream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: !!this.voiceConfig.echoCancellation,
          noiseSuppression: !!this.voiceConfig.noiseSuppression,
          autoGainControl: !!this.voiceConfig.autoGainControl
        },
        video: false
      });
    } catch (err) {
      console.warn("Microphone not available, using silent stream for listen-only mode:", err);
      this.showToast("⚠️ 未获取到麦克风输入权限，已自动切换为「仅收听模式」", "info");
      try {
        const AudioContext = window.AudioContext || window.webkitAudioContext;
        const silentCtx = new AudioContext();
        const dest = silentCtx.createMediaStreamDestination();
        this.voiceLocalStream = dest.stream;
      } catch (e) {
        this.voiceLocalStream = null;
      }
    }

    this.startLocalVoiceVAD();
    this.sendMsg("VOICE_JOIN", { room_id: this.currentRoom.id });
  }

  onVoiceJoinResp(data) {
    this.voiceConnected = true;
    this.voiceRoomId = data.room_id || (this.currentRoom ? this.currentRoom.id : null);
    this.voiceParticipants.clear();
    this.voiceParticipants.add(this.username);
    this.voiceStates.set(this.username, {
      is_speaking: false,
      is_muted: this.voiceState.isMuted,
      is_deafened: this.voiceState.isDeafened
    });

    const peers = data.peers || [];
    peers.forEach(peer => {
      if (peer && peer !== this.username) {
        this.voiceParticipants.add(peer);
        this.voiceStates.set(peer, { is_speaking: false, is_muted: false, is_deafened: false });
      }
    });

    this.playDiscordChime("join");
    this.showToast(`🎧 已成功连接至 #${this.voiceRoomId} 房间语音频道！`, "success");
    this.updateVoiceDockUI();
    this.renderVoiceMembersGrid();

    // Broadcast initial state
    this.sendMsg("VOICE_STATE", {
      room_id: this.voiceRoomId,
      is_speaking: false,
      is_muted: this.voiceState.isMuted,
      is_deafened: this.voiceState.isDeafened
    });

    // As newcomer, initiate WebRTC peer connections with all existing voice members
    peers.forEach(peer => {
      if (peer && peer !== this.username) {
        this.initiatePeerConnection(peer);
      }
    });
  }

  onVoiceUserJoined(data) {
    const user = data.username;
    if (!user || user === this.username) return;
    this.voiceParticipants.add(user);
    this.voiceStates.set(user, { is_speaking: false, is_muted: false, is_deafened: false });
    this.playDiscordChime("join");
    this.showToast(`🎧 选手 [${user}] 加入了语音频道`, "info");
    this.updateVoiceDockUI();
    this.renderVoiceMembersGrid();
  }

  onVoiceUserLeft(data) {
    const user = data.username;
    if (!user) return;
    if (this.voicePeerConnections.has(user)) {
      try {
        this.voicePeerConnections.get(user).close();
      } catch (e) {}
      this.voicePeerConnections.delete(user);
    }
    if (this.voiceRemoteAudioElements.has(user)) {
      try {
        const audio = this.voiceRemoteAudioElements.get(user);
        audio.pause();
        audio.srcObject = null;
        audio.remove();
      } catch (e) {}
      this.voiceRemoteAudioElements.delete(user);
    }
    this.voiceParticipants.delete(user);
    this.voiceStates.delete(user);
    this.playDiscordChime("leave");
    this.showToast(`🚪 选手 [${user}] 退出了语音频道`, "info");
    this.updateVoiceDockUI();
    this.renderVoiceMembersGrid();
  }

  onVoiceLeaveResp(data) {
    this.cleanupVoiceSession();
    this.playDiscordChime("leave");
    this.showToast("已退出当前语音频道", "info");
    this.updateVoiceDockUI();
    this.renderVoiceMembersGrid();
  }

  handleLeaveVoice(silent = false) {
    if (!this.voiceConnected && !this.voiceRoomId) return;
    const roomId = this.voiceRoomId || (this.currentRoom ? this.currentRoom.id : null);
    if (roomId) {
      this.sendMsg("VOICE_LEAVE", { room_id: roomId });
    }
    this.cleanupVoiceSession();
    if (!silent) {
      this.playDiscordChime("leave");
      this.showToast("已断开语音通话", "info");
    }
    this.updateVoiceDockUI();
    this.renderVoiceMembersGrid();
  }

  cleanupVoiceSession() {
    this.voiceConnected = false;
    this.voiceRoomId = null;
    this.voiceParticipants.clear();
    this.voiceStates.clear();
    this.voiceState.isSpeaking = false;

    // Stop local media tracks
    if (this.voiceLocalStream) {
      try {
        this.voiceLocalStream.getTracks().forEach(t => t.stop());
      } catch (e) {}
      this.voiceLocalStream = null;
    }

    // Close peer connections
    this.voicePeerConnections.forEach(pc => {
      try {
        pc.close();
      } catch (e) {}
    });
    this.voicePeerConnections.clear();

    // Remove remote audio elements
    this.voiceRemoteAudioElements.forEach(audio => {
      try {
        audio.pause();
        audio.srcObject = null;
        audio.remove();
      } catch (e) {}
    });
    this.voiceRemoteAudioElements.clear();

    // Stop VAD
    this.stopVoiceVAD();
  }

  createPeerConnection(peerUser, isInitiator) {
    if (this.voicePeerConnections.has(peerUser)) {
      try {
        this.voicePeerConnections.get(peerUser).close();
      } catch (e) {}
    }

    const pc = new RTCPeerConnection(this.voiceRtcConfig);

    if (this.voiceLocalStream) {
      this.voiceLocalStream.getTracks().forEach(track => {
        pc.addTrack(track, this.voiceLocalStream);
      });
    }

    pc.onicecandidate = (event) => {
      if (event.candidate) {
        this.sendMsg("VOICE_SIGNAL", {
          room_id: this.voiceRoomId,
          target_user: peerUser,
          signal: {
            type: "candidate",
            candidate: event.candidate
          }
        });
      }
    };

    pc.ontrack = (event) => {
      const remoteStream = event.streams[0];
      let audioEl = this.voiceRemoteAudioElements.get(peerUser);
      if (!audioEl) {
        audioEl = document.createElement("audio");
        audioEl.autoplay = true;
        audioEl.setAttribute("playsinline", "true");
        audioEl.style.display = "none";
        document.body.appendChild(audioEl);
        this.voiceRemoteAudioElements.set(peerUser, audioEl);
      }
      audioEl.srcObject = remoteStream;
      audioEl.volume = this.voiceState.isDeafened ? 0 : this.voiceConfig.outputVol;
      audioEl.play().catch(e => console.warn("Remote audio play error:", e));

      this.attachRemoteVAD(peerUser, remoteStream);
    };

    pc.onconnectionstatechange = () => {
      if (pc.connectionState === "connected") {
        this.updateVoiceDockUI();
      }
    };

    this.voicePeerConnections.set(peerUser, pc);
    return pc;
  }

  async initiatePeerConnection(peerUser) {
    try {
      const pc = this.createPeerConnection(peerUser, true);
      const offer = await pc.createOffer({ offerToReceiveAudio: true });
      await pc.setLocalDescription(offer);
      this.sendMsg("VOICE_SIGNAL", {
        room_id: this.voiceRoomId,
        target_user: peerUser,
        signal: {
          type: "offer",
          sdp: offer
        }
      });
    } catch (err) {
      console.warn(`Failed to initiate WebRTC offer to ${peerUser}:`, err);
    }
  }

  async onVoiceSignal(data) {
    const from = data.from;
    const signal = data.signal;
    if (!from || !signal) return;

    try {
      if (signal.type === "offer") {
        const pc = this.createPeerConnection(from, false);
        await pc.setRemoteDescription(new RTCSessionDescription(signal.sdp));
        const answer = await pc.createAnswer();
        await pc.setLocalDescription(answer);
        this.sendMsg("VOICE_SIGNAL", {
          room_id: this.voiceRoomId,
          target_user: from,
          signal: {
            type: "answer",
            sdp: answer
          }
        });
      } else if (signal.type === "answer") {
        const pc = this.voicePeerConnections.get(from);
        if (pc) {
          await pc.setRemoteDescription(new RTCSessionDescription(signal.sdp));
        }
      } else if (signal.type === "candidate") {
        const pc = this.voicePeerConnections.get(from);
        if (pc && signal.candidate) {
          await pc.addIceCandidate(new RTCIceCandidate(signal.candidate));
        }
      }
    } catch (err) {
      console.warn(`Error handling voice signal from ${from}:`, err);
    }
  }

  onVoiceState(data) {
    const user = data.username;
    if (!user) return;
    this.voiceStates.set(user, {
      is_speaking: !!data.is_speaking,
      is_muted: !!data.is_muted,
      is_deafened: !!data.is_deafened
    });
    this.updateUserVoiceCardUI(user);
  }

  toggleVoiceMute() {
    if (!this.voiceConnected) {
      this.showToast("请先加入语音频道", "warning");
      return;
    }
    if (this.voiceState.isDeafened) {
      this.voiceState.isDeafened = false;
      this.voiceRemoteAudioElements.forEach(el => el.volume = this.voiceConfig.outputVol);
    }

    this.voiceState.isMuted = !this.voiceState.isMuted;
    if (this.voiceLocalStream) {
      this.voiceLocalStream.getAudioTracks().forEach(t => t.enabled = !this.voiceState.isMuted);
    }
    if (this.voiceState.isMuted) {
      this.voiceState.isSpeaking = false;
    }

    this.playDiscordChime(this.voiceState.isMuted ? "mute" : "unmute");
    this.sendMsg("VOICE_STATE", {
      room_id: this.voiceRoomId,
      is_speaking: this.voiceState.isSpeaking,
      is_muted: this.voiceState.isMuted,
      is_deafened: this.voiceState.isDeafened
    });

    this.updateVoiceDockUI();
    this.updateUserVoiceCardUI(this.username);
    this.showToast(this.voiceState.isMuted ? "已静音麦克风 (Ctrl+Shift+M)" : "麦克风已开启", "info");
  }

  toggleVoiceDeafen() {
    if (!this.voiceConnected) {
      this.showToast("请先加入语音频道", "warning");
      return;
    }

    this.voiceState.isDeafened = !this.voiceState.isDeafened;
    if (this.voiceState.isDeafened) {
      this.voiceState.isMuted = true;
      if (this.voiceLocalStream) {
        this.voiceLocalStream.getAudioTracks().forEach(t => t.enabled = false);
      }
      this.voiceState.isSpeaking = false;
    }

    this.voiceRemoteAudioElements.forEach(el => {
      el.volume = this.voiceState.isDeafened ? 0 : this.voiceConfig.outputVol;
    });

    this.playDiscordChime(this.voiceState.isDeafened ? "deafen" : "undeafen");
    this.sendMsg("VOICE_STATE", {
      room_id: this.voiceRoomId,
      is_speaking: this.voiceState.isSpeaking,
      is_muted: this.voiceState.isMuted,
      is_deafened: this.voiceState.isDeafened
    });

    this.updateVoiceDockUI();
    this.updateUserVoiceCardUI(this.username);
    this.showToast(this.voiceState.isDeafened ? "已开启拒听/闭音 (Ctrl+Shift+D)" : "已恢复接收声音", "info");
  }

  startLocalVoiceVAD() {
    this.stopVoiceVAD();
    if (!this.voiceLocalStream) return;

    try {
      const AudioContext = window.AudioContext || window.webkitAudioContext;
      if (!this.voiceAudioCtx) this.voiceAudioCtx = new AudioContext();
      if (this.voiceAudioCtx.state === "suspended") this.voiceAudioCtx.resume();

      const source = this.voiceAudioCtx.createMediaStreamSource(this.voiceLocalStream);
      this.voiceLocalAnalyser = this.voiceAudioCtx.createAnalyser();
      this.voiceLocalAnalyser.fftSize = 256;
      source.connect(this.voiceLocalAnalyser);

      const dataArray = new Uint8Array(this.voiceLocalAnalyser.frequencyBinCount);
      let speakingHoldCount = 0;

      this.voiceVadInterval = setInterval(() => {
        if (!this.voiceLocalAnalyser) return;
        this.voiceLocalAnalyser.getByteFrequencyData(dataArray);

        let sum = 0;
        for (let i = 0; i < dataArray.length; i++) {
          sum += dataArray[i];
        }
        const avg = sum / dataArray.length;
        const normalized = Math.min(100, Math.round((avg / 128) * 100));

        // Update settings modal meter if open
        if (this.voiceLiveMeter && this.modalVoiceSettings && this.modalVoiceSettings.style.display !== "none") {
          this.voiceLiveMeter.style.width = `${normalized}%`;
        }

        // VAD threshold
        const isAudioActive = avg > 14;
        if (isAudioActive && !this.voiceState.isMuted && !this.voiceState.isDeafened) {
          speakingHoldCount = 6; // hold for ~360ms
          if (!this.voiceState.isSpeaking) {
            this.voiceState.isSpeaking = true;
            this.sendMsg("VOICE_STATE", {
              room_id: this.voiceRoomId,
              is_speaking: true,
              is_muted: false,
              is_deafened: false
            });
            this.updateUserVoiceCardUI(this.username);
          }
        } else {
          if (speakingHoldCount > 0) {
            speakingHoldCount--;
          } else if (this.voiceState.isSpeaking) {
            this.voiceState.isSpeaking = false;
            this.sendMsg("VOICE_STATE", {
              room_id: this.voiceRoomId,
              is_speaking: false,
              is_muted: this.voiceState.isMuted,
              is_deafened: this.voiceState.isDeafened
            });
            this.updateUserVoiceCardUI(this.username);
          }
        }
      }, 60);
    } catch (err) {
      console.warn("Local VAD setup error:", err);
    }
  }

  stopVoiceVAD() {
    if (this.voiceVadInterval) {
      clearInterval(this.voiceVadInterval);
      this.voiceVadInterval = null;
    }
    this.voiceLocalAnalyser = null;
  }

  attachRemoteVAD(peerUser, stream) {
    try {
      const AudioContext = window.AudioContext || window.webkitAudioContext;
      if (!this.voiceAudioCtx) this.voiceAudioCtx = new AudioContext();
      if (this.voiceAudioCtx.state === "suspended") this.voiceAudioCtx.resume();

      const source = this.voiceAudioCtx.createMediaStreamSource(stream);
      const analyser = this.voiceAudioCtx.createAnalyser();
      analyser.fftSize = 128;
      source.connect(analyser);

      const dataArray = new Uint8Array(analyser.frequencyBinCount);
      let hold = 0;

      const checkInterval = setInterval(() => {
        if (!this.voiceParticipants.has(peerUser)) {
          clearInterval(checkInterval);
          return;
        }
        analyser.getByteFrequencyData(dataArray);
        let sum = 0;
        for (let i = 0; i < dataArray.length; i++) sum += dataArray[i];
        const avg = sum / dataArray.length;

        if (avg > 14) {
          hold = 5;
          const curState = this.voiceStates.get(peerUser) || {};
          if (!curState.is_speaking) {
            curState.is_speaking = true;
            this.voiceStates.set(peerUser, curState);
            this.updateUserVoiceCardUI(peerUser);
          }
        } else {
          if (hold > 0) {
            hold--;
          } else {
            const curState = this.voiceStates.get(peerUser) || {};
            if (curState.is_speaking) {
              curState.is_speaking = false;
              this.voiceStates.set(peerUser, curState);
              this.updateUserVoiceCardUI(peerUser);
            }
          }
        }
      }, 80);
    } catch (e) {
      console.warn(`attachRemoteVAD error for ${peerUser}:`, e);
    }
  }

  updateVoiceDockUI() {
    if (!this.discordVoiceDock) return;

    if (this.voiceConnected) {
      if (this.voiceStatusIndicator) this.voiceStatusIndicator.classList.add("connected");
      if (this.voiceConnDot) {
        this.voiceConnDot.className = "voice-conn-dot connected";
      }
      if (this.voiceConnTitle) this.voiceConnTitle.textContent = "RTC 语音已连接";
      if (this.voiceConnDesc) {
        const roomName = this.currentRoom ? this.currentRoom.name : `#${this.voiceRoomId}`;
        this.voiceConnDesc.textContent = `${roomName} | Discord 频道`;
      }
      if (this.voiceRttTag) {
        this.voiceRttTag.style.display = "inline-flex";
        this.voiceRttTag.textContent = `RTC ${Math.round(this.rttMs || 12)}ms`;
      }
      if (this.voiceRoomTarget) {
        this.voiceRoomTarget.style.display = "flex";
        if (this.voiceRoomNameText) {
          this.voiceRoomNameText.textContent = this.currentRoom ? this.currentRoom.name : `房间 #${this.voiceRoomId}`;
        }
        if (this.voiceMemberCountBadge) {
          this.voiceMemberCountBadge.textContent = `${this.voiceParticipants.size} 人在麦`;
        }
      }
      if (this.btnJoinVoiceMain) this.btnJoinVoiceMain.style.display = "none";
      if (this.voiceActiveCtrls) this.voiceActiveCtrls.style.display = "flex";

      if (this.btnVoiceMute) {
        this.btnVoiceMute.classList.toggle("active", this.voiceState.isMuted);
        if (this.voiceMuteIcon) this.voiceMuteIcon.textContent = this.voiceState.isMuted ? "🔇" : "🎙️";
      }
      if (this.btnVoiceDeafen) {
        this.btnVoiceDeafen.classList.toggle("active", this.voiceState.isDeafened);
        if (this.voiceDeafenIcon) this.voiceDeafenIcon.textContent = this.voiceState.isDeafened ? "🔇" : "🎧";
      }
    } else {
      if (this.voiceStatusIndicator) this.voiceStatusIndicator.classList.remove("connected");
      if (this.voiceConnDot) {
        this.voiceConnDot.className = "voice-conn-dot";
      }
      if (this.voiceConnTitle) this.voiceConnTitle.textContent = "语音未连接";
      if (this.voiceConnDesc) {
        this.voiceConnDesc.textContent = this.currentRoom ? `已在房间 #${this.currentRoom.id}，点击下方开麦` : "进入房间可开启全双工连麦";
      }
      if (this.voiceRttTag) this.voiceRttTag.style.display = "none";
      if (this.voiceRoomTarget) this.voiceRoomTarget.style.display = "none";
      if (this.btnJoinVoiceMain) {
        this.btnJoinVoiceMain.style.display = "flex";
        this.btnJoinVoiceMain.disabled = !this.currentRoom;
        this.btnJoinVoiceMain.innerHTML = `<span>🎧 ${this.currentRoom ? "进入房间语音" : "未在房间"}</span>`;
      }
      if (this.voiceActiveCtrls) this.voiceActiveCtrls.style.display = "none";
    }

    if (this.voiceStageCount) {
      this.voiceStageCount.textContent = `${this.voiceParticipants.size} 人在麦`;
    }
    if (this.btnQuickJoinVoiceStage) {
      this.btnQuickJoinVoiceStage.textContent = this.voiceConnected ? "📞 退出连麦" : "🎧 加入连麦";
      this.btnQuickJoinVoiceStage.className = this.voiceConnected ? "btn btn-xs btn-outline-danger" : "btn btn-xs btn-outline-cyan";
      this.btnQuickJoinVoiceStage.disabled = !this.currentRoom && !this.voiceConnected;
    }
  }

  renderVoiceMembersGrid() {
    if (!this.voiceMembersGrid) return;

    if (!this.currentRoom || this.voiceParticipants.size === 0) {
      if (this.voiceEmptyState) this.voiceEmptyState.style.display = "flex";
      this.voiceMembersGrid.innerHTML = "";
      if (this.voiceEmptyState) this.voiceMembersGrid.appendChild(this.voiceEmptyState);
      return;
    }

    if (this.voiceEmptyState) this.voiceEmptyState.style.display = "none";
    this.voiceMembersGrid.innerHTML = "";

    const allUsers = Array.from(this.voiceParticipants);
    allUsers.forEach(username => {
      const isSelf = username === this.username;
      const state = isSelf ? this.voiceState : (this.voiceStates.get(username) || {});
      const isSpeaking = !!state.isSpeaking || !!state.is_speaking;
      const isMuted = !!state.isMuted || !!state.is_muted;
      const isDeafened = !!state.isDeafened || !!state.is_deafened;

      let statusIcon = "";
      if (isDeafened) statusIcon = "🔇";
      else if (isMuted) statusIcon = "🎙️🚫";

      let userAvatar = isSelf ? this.avatar : "👤";
      if (!isSelf) {
        const matchUser = this.onlineUsers.find(u => (u.username || u) === username);
        if (matchUser && matchUser.avatar) userAvatar = matchUser.avatar;
      }

      const card = document.createElement("div");
      card.className = `voice-user-card ${isSpeaking ? 'speaking' : ''} ${isMuted ? 'muted' : ''} ${isDeafened ? 'deafened' : ''}`;
      card.id = `voiceCard_${username}`;
      card.dataset.username = username;

      card.innerHTML = `
        <div class="voice-avatar-wrap">
          <span class="voice-avatar">${userAvatar}</span>
          ${statusIcon ? `<span class="voice-state-pill">${statusIcon}</span>` : ''}
        </div>
        <div class="voice-user-meta">
          <span class="voice-user-name" title="${username}">${username} ${isSelf ? '(我)' : ''}</span>
          <span class="voice-waveform">
            <span></span><span></span><span></span><span></span>
          </span>
        </div>
      `;

      if (!isSelf) {
        card.style.cursor = "pointer";
        card.title = "点击可快捷私聊或进行互动管制";
        card.addEventListener("click", (e) => {
          e.stopPropagation();
          this.openUserContextMenu(e, username, "player");
        });
      }

      this.voiceMembersGrid.appendChild(card);
    });
  }

  updateUserVoiceCardUI(username) {
    const card = document.getElementById(`voiceCard_${username}`);
    if (!card) return;

    const isSelf = username === this.username;
    const state = isSelf ? this.voiceState : (this.voiceStates.get(username) || {});
    const isSpeaking = !!state.isSpeaking || !!state.is_speaking;
    const isMuted = !!state.isMuted || !!state.is_muted;
    const isDeafened = !!state.isDeafened || !!state.is_deafened;

    card.classList.toggle("speaking", isSpeaking);
    card.classList.toggle("muted", isMuted);
    card.classList.toggle("deafened", isDeafened);

    let statusIcon = "";
    if (isDeafened) statusIcon = "🔇";
    else if (isMuted) statusIcon = "🎙️🚫";

    const avatarWrap = card.querySelector(".voice-avatar-wrap");
    if (avatarWrap) {
      let pill = avatarWrap.querySelector(".voice-state-pill");
      if (statusIcon) {
        if (!pill) {
          pill = document.createElement("span");
          pill.className = "voice-state-pill";
          avatarWrap.appendChild(pill);
        }
        pill.textContent = statusIcon;
      } else if (pill) {
        pill.remove();
      }
    }
  }

  openVoiceSettings() {
    if (this.modalVoiceSettings) {
      this.modalVoiceSettings.style.display = "flex";
    }
    if (this.sliderVoiceInputGain) {
      this.sliderVoiceInputGain.value = Math.round(this.voiceConfig.inputGain * 100);
    }
    if (this.lblVoiceGainVal) {
      this.lblVoiceGainVal.textContent = `${Math.round(this.voiceConfig.inputGain * 100)}%`;
    }
    if (this.sliderVoiceOutputVol) {
      this.sliderVoiceOutputVol.value = Math.round(this.voiceConfig.outputVol * 100);
    }
    if (this.lblVoiceOutVal) {
      this.lblVoiceOutVal.textContent = `${Math.round(this.voiceConfig.outputVol * 100)}%`;
    }
    if (this.chkEchoCancellation) this.chkEchoCancellation.checked = !!this.voiceConfig.echoCancellation;
    if (this.chkNoiseSuppression) this.chkNoiseSuppression.checked = !!this.voiceConfig.noiseSuppression;
    if (this.chkAutoGain) this.chkAutoGain.checked = !!this.voiceConfig.autoGainControl;
    if (this.chkDiscordSounds) this.chkDiscordSounds.checked = !!this.voiceConfig.playSounds;
  }

  closeVoiceSettings() {
    if (this.modalVoiceSettings) {
      this.modalVoiceSettings.style.display = "none";
    }
  }

  saveVoiceSettings() {
    if (this.chkEchoCancellation) this.voiceConfig.echoCancellation = this.chkEchoCancellation.checked;
    if (this.chkNoiseSuppression) this.voiceConfig.noiseSuppression = this.chkNoiseSuppression.checked;
    if (this.chkAutoGain) this.voiceConfig.autoGainControl = this.chkAutoGain.checked;
    if (this.chkDiscordSounds) this.voiceConfig.playSounds = this.chkDiscordSounds.checked;
    this.closeVoiceSettings();
    this.showToast("⚙️ 语音参数设置已保存并生效！", "success");
  }


  // =========================================================================
  // ArenaX Social System: Profile, Customization, Friends, Room Invite & Notifs
  // =========================================================================

  initSocialElements() {
    // Navigation & Badges
    this.btnOpenFriends = document.getElementById("btnOpenFriends");
    this.friendsBadge = document.getElementById("friendsBadge");
    this.btnNotificationBell = document.getElementById("btnNotificationBell");
    this.notifBadge = document.getElementById("notifBadge");
    this.btnInviteFriendToRoom = document.getElementById("btnInviteFriendToRoom");
    this.userPill = document.getElementById("userPill");

    // Profile View Modal
    this.modalUserProfile = document.getElementById("modalUserProfile");
    this.profileCardBox = document.getElementById("profileCardBox");
    this.profileCardBanner = document.getElementById("profileCardBanner");
    this.btnCloseUserProfile = document.getElementById("btnCloseUserProfile");
    this.profileAvatarWrap = document.getElementById("profileAvatarWrap");
    this.profileAvatarDisplay = document.getElementById("profileAvatarDisplay");
    this.profileStatusDot = document.getElementById("profileStatusDot");
    this.profileUsernameText = document.getElementById("profileUsernameText");
    this.profileRoleBadge = document.getElementById("profileRoleBadge");
    this.profileStatusDesc = document.getElementById("profileStatusDesc");
    this.profileStatusLabel = document.getElementById("profileStatusLabel");
    this.profileBioBox = document.getElementById("profileBioBox");
    this.profileBioText = document.getElementById("profileBioText");
    this.profileTagsList = document.getElementById("profileTagsList");
    this.profileStatsSection = document.getElementById("profileStatsSection");
    this.profileStatsGrid = document.getElementById("profileStatsGrid");
    this.profileStatsPrivateTip = document.getElementById("profileStatsPrivateTip");
    this.pStatTotal = document.getElementById("pStatTotal");
    this.pStatWins = document.getElementById("pStatWins");
    this.pStatRate = document.getElementById("pStatRate");
    this.pStatScore = document.getElementById("pStatScore");
    this.profileRoomSection = document.getElementById("profileRoomSection");
    this.profileRoomCard = document.getElementById("profileRoomCard");
    this.pRoomTag = document.getElementById("pRoomTag");
    this.pRoomName = document.getElementById("pRoomName");
    this.btnProfileEnterRoom = document.getElementById("btnProfileEnterRoom");
    this.pMetaFriendsCount = document.getElementById("pMetaFriendsCount");
    this.pMetaRegDate = document.getElementById("pMetaRegDate");
    this.profileActionsFooter = document.getElementById("profileActionsFooter");

    // Profile Edit Modal
    this.modalProfileEdit = document.getElementById("modalProfileEdit");
    this.btnCloseProfileEdit = document.getElementById("btnCloseProfileEdit");
    this.inputEditNickname = document.getElementById("inputEditNickname");
    this.editAvatarPreview = document.getElementById("editAvatarPreview");
    this.inputAvatarUploadFile = document.getElementById("inputAvatarUploadFile");
    this.btnUploadAvatarTrigger = document.getElementById("btnUploadAvatarTrigger");
    this.lblCurrentAvatarType = document.getElementById("lblCurrentAvatarType");
    this.editAvatarPresetGrid = document.getElementById("editAvatarPresetGrid");
    this.inputEditBio = document.getElementById("inputEditBio");
    this.lblBioCharCount = document.getElementById("lblBioCharCount");
    this.editTagsSelectorWrap = document.getElementById("editTagsSelectorWrap");
    this.editThemeSelectorGrid = document.getElementById("editThemeSelectorGrid");
    this.editBannerSelectorGrid = document.getElementById("editBannerSelectorGrid");
    this.selectProfileScope = document.getElementById("selectProfileScope");
    this.chkShowFriends = document.getElementById("chkShowFriends");
    this.chkShowStats = document.getElementById("chkShowStats");
    this.chkAllowStrangerWhisper = document.getElementById("chkAllowStrangerWhisper");
    this.btnCancelEditProfile = document.getElementById("btnCancelEditProfile");
    this.btnSaveProfile = document.getElementById("btnSaveProfile");

    // Friends Management Center
    this.modalFriends = document.getElementById("modalFriends");
    this.btnCloseFriends = document.getElementById("btnCloseFriends");
    this.tabBtnFriendsList = document.getElementById("tabBtnFriendsList");
    this.badgeFriendsCount = document.getElementById("badgeFriendsCount");
    this.tabBtnFriendRequests = document.getElementById("tabBtnFriendRequests");
    this.badgeRequestsCount = document.getElementById("badgeRequestsCount");
    this.tabBtnBlacklist = document.getElementById("tabBtnBlacklist");
    this.badgeBlacklistCount = document.getElementById("badgeBlacklistCount");
    this.tabBtnAddFriend = document.getElementById("tabBtnAddFriend");
    this.paneFriendsList = document.getElementById("paneFriendsList");
    this.inputFilterFriends = document.getElementById("inputFilterFriends");
    this.btnRefreshFriendsList = document.getElementById("btnRefreshFriendsList");
    this.friendsListWrap = document.getElementById("friendsListWrap");
    this.paneFriendRequests = document.getElementById("paneFriendRequests");
    this.requestsListWrap = document.getElementById("requestsListWrap");
    this.paneBlacklist = document.getElementById("paneBlacklist");
    this.blacklistWrap = document.getElementById("blacklistWrap");
    this.paneAddFriend = document.getElementById("paneAddFriend");
    this.inputSearchTargetUser = document.getElementById("inputSearchTargetUser");
    this.btnDoSearchUser = document.getElementById("btnDoSearchUser");
    this.searchUserResultBox = document.getElementById("searchUserResultBox");

    // Room Invite Modal
    this.modalRoomInvite = document.getElementById("modalRoomInvite");
    this.btnCloseRoomInvite = document.getElementById("btnCloseRoomInvite");
    this.roomInviteList = document.getElementById("roomInviteList");

    // Room Invite Notification Popover
    this.modalInviteNotice = document.getElementById("modalInviteNotice");
    this.lblInviteSenderText = document.getElementById("lblInviteSenderText");
    this.lblInviteRoomInfo = document.getElementById("lblInviteRoomInfo");
    this.btnDeclineInvite = document.getElementById("btnDeclineInvite");
    this.btnAcceptInvite = document.getElementById("btnAcceptInvite");

    // Notification Center Modal
    this.modalNotificationCenter = document.getElementById("modalNotificationCenter");
    this.btnCloseNotifCenter = document.getElementById("btnCloseNotifCenter");
    this.lblNotifSummary = document.getElementById("lblNotifSummary");
    this.btnMarkAllNotifsRead = document.getElementById("btnMarkAllNotifsRead");
    this.notifItemsList = document.getElementById("notifItemsList");

    // Prompt Modals
    this.modalAddFriendPrompt = document.getElementById("modalAddFriendPrompt");
    this.btnCloseAddFriendPrompt = document.getElementById("btnCloseAddFriendPrompt");
    this.lblTargetAddFriendName = document.getElementById("lblTargetAddFriendName");
    this.inputFriendVerifyMsg = document.getElementById("inputFriendVerifyMsg");
    this.btnCancelAddFriendPrompt = document.getElementById("btnCancelAddFriendPrompt");
    this.btnConfirmSendFriendReq = document.getElementById("btnConfirmSendFriendReq");

    this.modalRemarkPrompt = document.getElementById("modalRemarkPrompt");
    this.btnCloseRemarkPrompt = document.getElementById("btnCloseRemarkPrompt");
    this.lblRemarkTargetName = document.getElementById("lblRemarkTargetName");
    this.inputFriendRemarkVal = document.getElementById("inputFriendRemarkVal");
    this.btnCancelRemarkPrompt = document.getElementById("btnCancelRemarkPrompt");
    this.btnConfirmSaveRemark = document.getElementById("btnConfirmSaveRemark");

    // Context Menu Extra Items
    this.ctxActionProfile = document.getElementById("ctxActionProfile");
    this.ctxActionAddFriend = document.getElementById("ctxActionAddFriend");
  }

  bindSocialEvents() {
    // Navigation Buttons
    if (this.btnOpenFriends) {
      this.btnOpenFriends.addEventListener("click", () => this.openFriendsCenter("list"));
    }
    if (this.btnNotificationBell) {
      this.btnNotificationBell.addEventListener("click", () => this.openNotificationCenter());
    }
    if (this.btnInviteFriendToRoom) {
      this.btnInviteFriendToRoom.addEventListener("click", () => this.openRoomInviteModal());
    }

    // Modal Close Buttons
    const bindClose = (btn, modal) => {
      if (btn && modal) {
        btn.addEventListener("click", () => {
          modal.style.display = "none";
          modal.classList.remove("open");
        });
      }
    };
    bindClose(this.btnCloseUserProfile, this.modalUserProfile);
    bindClose(this.btnCloseProfileEdit, this.modalProfileEdit);
    bindClose(this.btnCloseFriends, this.modalFriends);
    bindClose(this.btnCloseRoomInvite, this.modalRoomInvite);
    bindClose(this.btnCloseNotifCenter, this.modalNotificationCenter);
    bindClose(this.btnCloseAddFriendPrompt, this.modalAddFriendPrompt);
    bindClose(this.btnCloseRemarkPrompt, this.modalRemarkPrompt);

    // Context Menu Extra Bindings
    if (this.ctxActionProfile) {
      this.ctxActionProfile.addEventListener("click", () => {
        this.closeUserContextMenu();
        if (this.ctxTargetUser) this.openUserProfile(this.ctxTargetUser);
      });
    }
    if (this.ctxActionAddFriend) {
      this.ctxActionAddFriend.addEventListener("click", () => {
        this.closeUserContextMenu();
        if (this.ctxTargetUser) this.promptAddFriend(this.ctxTargetUser);
      });
    }

    // Profile Room Entrance
    if (this.btnProfileEnterRoom) {
      this.btnProfileEnterRoom.addEventListener("click", () => {
        const roomId = this.btnProfileEnterRoom.dataset.roomId;
        if (roomId) {
          this.closeUserProfile();
          this.joinRoom(roomId);
        }
      });
    }

    // Profile Edit Events
    if (this.btnCancelEditProfile) {
      this.btnCancelEditProfile.addEventListener("click", () => this.closeProfileEdit());
    }
    if (this.btnSaveProfile) {
      this.btnSaveProfile.addEventListener("click", () => this.saveProfileEdit());
    }
    if (this.inputEditNickname) {
      this.inputEditNickname.addEventListener("keydown", (e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          this.saveProfileEdit();
        }
      });
    }
    if (this.inputEditBio) {
      this.inputEditBio.addEventListener("keydown", (e) => {
        if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
          e.preventDefault();
          this.saveProfileEdit();
        }
      });
    }

    // Profile Edit Tab Switching
    document.querySelectorAll(".profile-tab-btn").forEach(btn => {
      btn.addEventListener("click", () => {
        const tabTarget = btn.dataset.tab;
        document.querySelectorAll(".profile-tab-btn").forEach(b => b.classList.toggle("active", b === btn));
        document.querySelectorAll(".profile-tab-pane").forEach(pane => {
          const isMatch = pane.id === tabTarget;
          pane.classList.toggle("active", isMatch);
          pane.style.display = isMatch ? "block" : "none";
        });
      });
    });
    if (this.inputEditBio) {
      this.inputEditBio.addEventListener("input", () => {
        if (this.lblBioCharCount) {
          this.lblBioCharCount.textContent = `${this.inputEditBio.value.length}/100`;
        }
      });
    }
    if (this.btnUploadAvatarTrigger && this.inputAvatarUploadFile) {
      this.btnUploadAvatarTrigger.addEventListener("click", () => {
        this.inputAvatarUploadFile.click();
      });
      this.inputAvatarUploadFile.addEventListener("change", (e) => {
        if (e.target.files && e.target.files[0]) {
          this.uploadAvatarFile(e.target.files[0]);
        }
      });
    }

    // Friends Center Tabs
    const tabs = [
      { btn: this.tabBtnFriendsList, pane: this.paneFriendsList, name: "list" },
      { btn: this.tabBtnFriendRequests, pane: this.paneFriendRequests, name: "requests" },
      { btn: this.tabBtnBlacklist, pane: this.paneBlacklist, name: "blacklist" },
      { btn: this.tabBtnAddFriend, pane: this.paneAddFriend, name: "add" }
    ];
    tabs.forEach(t => {
      if (t.btn) {
        t.btn.addEventListener("click", () => this.switchFriendsTab(t.name));
      }
    });

    if (this.btnRefreshFriendsList) {
      this.btnRefreshFriendsList.addEventListener("click", () => {
        this.fetchFriendList();
        this.showToast("已刷新好友列表与状态", "info");
      });
    }

    if (this.inputFilterFriends) {
      this.inputFilterFriends.addEventListener("input", () => {
        this.renderFriendsList(this.friendsData.friends || []);
      });
    }

    if (this.btnDoSearchUser) {
      this.btnDoSearchUser.addEventListener("click", () => {
        const q = this.inputSearchTargetUser ? this.inputSearchTargetUser.value.trim() : "";
        this.searchUser(q);
      });
    }
    if (this.inputSearchTargetUser) {
      this.inputSearchTargetUser.addEventListener("keydown", (e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          this.searchUser(this.inputSearchTargetUser.value.trim());
        }
      });
    }

    // Invite Modal Actions
    if (this.btnAcceptInvite) {
      this.btnAcceptInvite.addEventListener("click", () => this.acceptRoomInvite());
    }
    if (this.btnDeclineInvite) {
      this.btnDeclineInvite.addEventListener("click", () => this.declineRoomInvite());
    }

    // Notification Center Actions
    if (this.btnMarkAllNotifsRead) {
      this.btnMarkAllNotifsRead.addEventListener("click", () => this.markAllNotifsRead());
    }

    // Add Friend Prompt Actions
    if (this.btnCancelAddFriendPrompt) {
      this.btnCancelAddFriendPrompt.addEventListener("click", () => this.closeAddFriendPrompt());
    }
    if (this.btnConfirmSendFriendReq) {
      this.btnConfirmSendFriendReq.addEventListener("click", () => this.confirmSendFriendRequest());
    }

    // Remark Prompt Actions
    if (this.btnCancelRemarkPrompt) {
      this.btnCancelRemarkPrompt.addEventListener("click", () => this.closeRemarkPrompt());
    }
    if (this.btnConfirmSaveRemark) {
      this.btnConfirmSaveRemark.addEventListener("click", () => this.confirmSaveRemark());
    }
  }

  renderAvatarHtml(avatar, extraClass = "") {
    if (!avatar) return `<span class="avatar-char ${extraClass}">🦊</span>`;
    if (avatar.startsWith("/") || avatar.startsWith("http") || avatar.includes(".")) {
      return `<img src="${avatar}" class="avatar-img ${extraClass}" alt="avatar" onerror="this.onerror=null;this.parentElement.textContent='🦊';">`;
    }
    return `<span class="avatar-char ${extraClass}">${avatar}</span>`;
  }

  // ---------------- Personal Profile Modal ----------------
  openUserProfile(username) {
    if (!username) return;
    this.activeProfileUsername = username;

    if (this.modalUserProfile) {
      this.modalUserProfile.style.display = "flex";
      this.modalUserProfile.classList.add("open");
    }

    // Show existing cached profile while fetching fresh state
    if (this.profileCache[username]) {
      this.renderUserProfileCard(this.profileCache[username]);
    } else {
      if (this.profileUsernameText) this.profileUsernameText.textContent = username;
      if (this.profileBioText) this.profileBioText.textContent = "资料正在加载中...";
      if (this.profileRoleBadge) this.profileRoleBadge.textContent = "玩家";
      if (this.profileStatusLabel) this.profileStatusLabel.textContent = "状态同步中...";
    }

    // Request from server
    this.sendMsg("PROFILE_GET", { username: username });
  }

  closeUserProfile() {
    this.activeProfileUsername = null;
    if (this.modalUserProfile) {
      this.modalUserProfile.style.display = "none";
      this.modalUserProfile.classList.remove("open");
    }
  }

  onProfileGetResp(data) {
    if (!data || !data.username) return;
    this.profileCache[data.username] = data;

    if (this.activeProfileUsername === data.username) {
      this.renderUserProfileCard(data);
    }
  }

  renderUserProfileCard(profile) {
    if (!this.modalUserProfile) return;

    // Theme & Banner styling
    const theme = profile.theme || "neon";
    const banner = profile.banner || "gradient-1";
    if (this.profileCardBox) {
      this.profileCardBox.className = `modal-card glass-card modal-profile-card profile-theme-${theme}`;
    }
    if (this.profileCardBanner) {
      this.profileCardBanner.className = `profile-banner banner-${banner}`;
    }

    // Avatar & Name
    if (this.profileAvatarDisplay) {
      this.profileAvatarDisplay.innerHTML = this.renderAvatarHtml(profile.avatar, "profile-avatar-inner");
    }
    if (this.profileUsernameText) {
      this.profileUsernameText.textContent = profile.username;
    }
    if (this.profileRoleBadge) {
      const isSpectator = profile.role === "spectator";
      this.profileRoleBadge.textContent = isSpectator ? "观战" : "选手";
      this.profileRoleBadge.className = `role-badge ${isSpectator ? 'role-spectator' : 'role-player'}`;
    }

    // Online Status Indicator
    const status = profile.online_status || "offline";
    const statusMap = {
      online: { label: "当前在线", class: "status-online" },
      in_game: { label: "抢答对局中", class: "status-game" },
      in_voice: { label: "连麦畅聊中", class: "status-voice" },
      offline: { label: "离线", class: "status-offline" }
    };
    const sMeta = statusMap[status] || statusMap.offline;
    if (this.profileStatusDot) {
      this.profileStatusDot.className = `profile-status-indicator ${sMeta.class}`;
    }
    if (this.profileStatusLabel) {
      this.profileStatusLabel.textContent = sMeta.label;
    }

    // Bio
    if (this.profileBioText) {
      this.profileBioText.textContent = profile.bio || "这个人很低调，什么都还没写~";
    }

    // Tags
    if (this.profileTagsList) {
      this.profileTagsList.innerHTML = "";
      const tags = profile.tags || [];
      if (tags.length === 0) {
        this.profileTagsList.innerHTML = `<span class="text-xs text-muted">暂未添加兴趣标签</span>`;
      } else {
        tags.forEach(tag => {
          const pill = document.createElement("span");
          pill.className = "profile-tag-pill";
          pill.textContent = tag;
          this.profileTagsList.appendChild(pill);
        });
      }
    }

    // Combat Stats
    if (this.profileStatsSection) {
      if (profile.stats_private) {
        if (this.profileStatsGrid) this.profileStatsGrid.style.display = "none";
        if (this.profileStatsPrivateTip) this.profileStatsPrivateTip.style.display = "block";
      } else {
        if (this.profileStatsGrid) this.profileStatsGrid.style.display = "grid";
        if (this.profileStatsPrivateTip) this.profileStatsPrivateTip.style.display = "none";

        const stats = profile.stats || {};
        const total = stats.total_matches || 0;
        const wins = stats.wins || 0;
        const rate = total > 0 ? ((wins / total) * 100).toFixed(1) + "%" : "0.0%";
        const score = stats.total_score || 0;

        if (this.pStatTotal) this.pStatTotal.textContent = total;
        if (this.pStatWins) this.pStatWins.textContent = wins;
        if (this.pStatRate) this.pStatRate.textContent = rate;
        if (this.pStatScore) this.pStatScore.textContent = score;
      }
    }

    // Resident / Current Room
    if (this.profileRoomSection) {
      if (profile.current_room && status !== "offline") {
        this.profileRoomSection.style.display = "block";
        if (this.pRoomName) this.pRoomName.textContent = profile.current_room.name || `对决擂台 #${profile.current_room.room_id}`;
        if (this.btnProfileEnterRoom) {
          this.btnProfileEnterRoom.dataset.roomId = profile.current_room.room_id;
        }
      } else {
        this.profileRoomSection.style.display = "none";
      }
    }

    // Meta Info
    if (this.pMetaFriendsCount) {
      this.pMetaFriendsCount.textContent = profile.friends_private ? "保密" : `${profile.friends_count || 0} 位好友`;
    }
    if (this.pMetaRegDate) {
      const regDate = profile.created_at ? profile.created_at.substring(0, 10) : "今日";
      this.pMetaRegDate.textContent = `注册于: ${regDate}`;
    }

    // Action Buttons Footer
    if (this.profileActionsFooter) {
      this.profileActionsFooter.innerHTML = "";

      if (profile.is_self) {
        const btnEdit = document.createElement("button");
        btnEdit.className = "btn btn-sm btn-primary";
        btnEdit.innerHTML = `<span>🎨 编辑主页与资料</span>`;
        btnEdit.addEventListener("click", () => {
          this.closeUserProfile();
          this.openProfileEditModal(profile);
        });
        this.profileActionsFooter.appendChild(btnEdit);
      } else {
        // Send Whisper
        const btnWhisper = document.createElement("button");
        btnWhisper.className = "btn btn-sm btn-outline-cyan";
        btnWhisper.innerHTML = `<span>💬 发送私聊</span>`;
        btnWhisper.addEventListener("click", () => {
          this.closeUserProfile();
          this.openPrivateChat(profile.username);
        });
        this.profileActionsFooter.appendChild(btnWhisper);

        // Friend Action (Add / Delete / Remark)
        if (profile.is_friend) {
          const btnRemark = document.createElement("button");
          btnRemark.className = "btn btn-sm btn-outline";
          btnRemark.innerHTML = `<span>📝 备注</span>`;
          btnRemark.addEventListener("click", () => {
            this.promptEditRemark(profile.username, profile.friend_remark || "");
          });
          this.profileActionsFooter.appendChild(btnRemark);

          const btnDel = document.createElement("button");
          btnDel.className = "btn btn-sm btn-outline-rose";
          btnDel.innerHTML = `<span>❌ 删除</span>`;
          btnDel.addEventListener("click", () => {
            this.deleteFriend(profile.username);
          });
          this.profileActionsFooter.appendChild(btnDel);
        } else {
          const btnAdd = document.createElement("button");
          btnAdd.className = "btn btn-sm btn-primary";
          btnAdd.innerHTML = `<span>➕ 加为好友</span>`;
          btnAdd.addEventListener("click", () => {
            this.sendFriendRequest(profile.username);
          });
          this.profileActionsFooter.appendChild(btnAdd);
        }

        // Block / Unblock Action
        if (profile.is_blocked) {
          const btnUnblock = document.createElement("button");
          btnUnblock.className = "btn btn-sm btn-outline";
          btnUnblock.innerHTML = `<span>移出黑名单</span>`;
          btnUnblock.addEventListener("click", () => {
            this.unblockUser(profile.username);
          });
          this.profileActionsFooter.appendChild(btnUnblock);
        } else {
          const btnBlock = document.createElement("button");
          btnBlock.className = "btn btn-sm btn-outline";
          btnBlock.style.opacity = "0.7";
          btnBlock.innerHTML = `<span>🚫 拉黑</span>`;
          btnBlock.addEventListener("click", () => {
            this.blockUser(profile.username);
          });
          this.profileActionsFooter.appendChild(btnBlock);
        }
      }
    }
  }

  // ---------------- Profile Edit Modal ----------------
  openProfileEditModal(profile = null) {
    const prof = profile || this.profileCache[this.username] || {
      username: this.username,
      avatar: this.avatar,
      bio: "",
      tags: [],
      theme: "neon",
      banner: "gradient-1",
      privacy: { scope: "public", show_friends: true, show_stats: true, allow_stranger_whisper: true }
    };

    this.editSelectedAvatar = prof.avatar || this.avatar || "🦊";
    this.editSelectedTheme = prof.theme || "neon";
    this.editSelectedBanner = prof.banner || "gradient-1";
    this.editSelectedTags = [...(prof.tags || [])];

    if (this.inputEditNickname) {
      this.inputEditNickname.value = prof.username || this.username;
    }
    if (this.inputEditBio) {
      this.inputEditBio.value = prof.bio || "";
      if (this.lblBioCharCount) {
        this.lblBioCharCount.textContent = `${this.inputEditBio.value.length}/100`;
      }
    }

    // Avatar preview
    this.updateEditAvatarPreview();

    // Preset Avatar grid click
    if (this.editAvatarPresetGrid) {
      this.editAvatarPresetGrid.querySelectorAll(".avatar-opt").forEach(opt => {
        opt.classList.toggle("selected", opt.dataset.avatar === this.editSelectedAvatar);
        opt.onclick = () => {
          this.editSelectedAvatar = opt.dataset.avatar;
          this.editAvatarPresetGrid.querySelectorAll(".avatar-opt").forEach(o => o.classList.remove("selected"));
          opt.classList.add("selected");
          this.updateEditAvatarPreview();
        };
      });
    }

    // Theme Selector Cards
    if (this.editThemeSelectorGrid) {
      this.editThemeSelectorGrid.querySelectorAll(".theme-card").forEach(card => {
        card.classList.toggle("selected", card.dataset.theme === this.editSelectedTheme);
        card.onclick = () => {
          this.editSelectedTheme = card.dataset.theme;
          this.editThemeSelectorGrid.querySelectorAll(".theme-card").forEach(c => c.classList.remove("selected"));
          card.classList.add("selected");
        };
      });
    }

    // Banner Gradient Cards
    if (this.editBannerSelectorGrid) {
      this.editBannerSelectorGrid.querySelectorAll(".banner-card, .banner-preview-item").forEach(card => {
        card.classList.toggle("selected", card.dataset.banner === this.editSelectedBanner);
        card.onclick = () => {
          this.editSelectedBanner = card.dataset.banner;
          this.editBannerSelectorGrid.querySelectorAll(".banner-card").forEach(c => c.classList.remove("selected"));
          card.classList.add("selected");
        };
      });
    }

    // Tags Pool rendering
    this.renderEditTagsSelector();

    // Privacy Form Controls
    const priv = prof.privacy || {};
    if (this.selectProfileScope) {
      this.selectProfileScope.value = priv.scope || "public";
    }
    if (this.chkShowFriends) {
      this.chkShowFriends.checked = priv.show_friends !== false;
    }
    if (this.chkShowStats) {
      this.chkShowStats.checked = priv.show_stats !== false;
    }
    if (this.chkAllowStrangerWhisper) {
      this.chkAllowStrangerWhisper.checked = priv.allow_stranger_whisper !== false;
    }

    // 打开时默认重置至第一个选项卡 (基础形象)
    const firstTabBtn = document.querySelector(".profile-tab-btn[data-tab='tab-profile-basic']");
    if (firstTabBtn) {
      firstTabBtn.click();
    }

    if (this.modalProfileEdit) {
      this.modalProfileEdit.style.display = "flex";
      this.modalProfileEdit.classList.add("open");
    }
  }

  closeProfileEdit() {
    if (this.modalProfileEdit) {
      this.modalProfileEdit.style.display = "none";
      this.modalProfileEdit.classList.remove("open");
    }
  }

  updateEditAvatarPreview() {
    if (!this.editAvatarPreview) return;
    this.editAvatarPreview.innerHTML = this.renderAvatarHtml(this.editSelectedAvatar, "edit-avatar-inner");
    if (this.lblCurrentAvatarType) {
      const isCustomImg = this.editSelectedAvatar.startsWith("/") || this.editSelectedAvatar.startsWith("http");
      this.lblCurrentAvatarType.textContent = isCustomImg ? "自定义图片头像" : "预设 Emoji 形象";
    }
  }

  renderEditTagsSelector() {
    if (!this.editTagsSelectorWrap) return;
    this.editTagsSelectorWrap.innerHTML = "";

    const candidatePool = [
      "🔥 抢答达人", "🧠 最强大脑", "⚡ 手速巅峰", "🎮 全能选手",
      "🎙️ 连麦歌神", "📚 百科全书", "🕶️ 高冷侦探", "🐱 喵星人",
      "☕ 佛系上分", "🛡️ 房主担当", "💎 满分战力", "🌟 社交花蝴蝶",
      "🚀 极客先锋", "🎯 百发百中", "🏆 擂台霸主", "🤖 AI之友"
    ];

    candidatePool.forEach(tag => {
      const pill = document.createElement("button");
      pill.type = "button";
      const isSelected = this.editSelectedTags.includes(tag);
      pill.className = `tag-chip ${isSelected ? 'selected' : ''}`;
      pill.textContent = tag;

      pill.addEventListener("click", () => {
        if (this.editSelectedTags.includes(tag)) {
          this.editSelectedTags = this.editSelectedTags.filter(t => t !== tag);
          pill.classList.remove("selected");
        } else {
          if (this.editSelectedTags.length >= 8) {
            this.showToast("最多只能选择 8 个兴趣标签哦~", "warning");
            return;
          }
          this.editSelectedTags.push(tag);
          pill.classList.add("selected");
        }
      });

      this.editTagsSelectorWrap.appendChild(pill);
    });
  }

  async uploadAvatarFile(file) {
    if (!file) return;
    if (file.size > 2 * 1024 * 1024) {
      this.showToast("头像图片过大，请选择 2MB 以内的图片", "error");
      return;
    }
    const allowed = ["image/jpeg", "image/png", "image/webp"];
    if (!allowed.includes(file.type)) {
      this.showToast("图片格式仅支持 JPG、PNG 或 WebP", "error");
      return;
    }

    const formData = new FormData();
    formData.append("file", file);
    formData.append("avatar", file);
    if (this.username) formData.append("username", this.username);

    try {
      this.showToast("正在上传自定义头像...", "info");
      const resp = await fetch("/api/user/avatar/upload", {
        method: "POST",
        headers: {
          "Authorization": `Bearer ${this.token}`
        },
        body: formData
      });
      const res = await resp.json();
      if (!resp.ok) {
        throw new Error(res.error || "头像上传失败");
      }

      this.editSelectedAvatar = res.avatar_url;
      this.avatar = res.avatar_url;
      localStorage.setItem("arenax_avatar", this.avatar);
      this.updateEditAvatarPreview();
      this.updateProfileUI();
      this.showToast("自定义头像上传成功！", "success");
    } catch (err) {
      this.showToast(`头像上传失败: ${err.message}`, "error");
    }
  }

  saveProfileEdit() {
    const newNickname = this.inputEditNickname ? this.inputEditNickname.value.trim() : "";
    const bio = this.inputEditBio ? this.inputEditBio.value.trim() : "";
    const scope = this.selectProfileScope ? this.selectProfileScope.value : "public";
    const showFriends = this.chkShowFriends ? this.chkShowFriends.checked : true;
    const showStats = this.chkShowStats ? this.chkShowStats.checked : true;
    const allowStrangerWhisper = this.chkAllowStrangerWhisper ? this.chkAllowStrangerWhisper.checked : true;

    if (!newNickname) {
      this.showToast("玩家昵称不能为空", "warning");
      return;
    }

    const payload = {
      new_nickname: newNickname !== this.username ? newNickname : undefined,
      avatar: this.editSelectedAvatar,
      bio: bio,
      tags: this.editSelectedTags,
      theme: this.editSelectedTheme,
      banner: this.editSelectedBanner,
      privacy: {
        scope: scope,
        show_friends: showFriends,
        show_stats: showStats,
        allow_stranger_whisper: allowStrangerWhisper
      }
    };

    this.sendMsg("PROFILE_UPDATE", payload);
  }

  onProfileUpdateResp(data) {
    if (!data) return;
    this.showToast((data.message) || "个人主页与社交设置已成功保存！", "success");

    const prof = data.profile || data;
    if (prof.username && prof.username !== this.username) {
      this.username = prof.username;
      localStorage.setItem("arenax_username", this.username);
    }
    if (prof.avatar) {
      this.avatar = prof.avatar;
      localStorage.setItem("arenax_avatar", this.avatar);
    }

    this.updateProfileUI();
    this.closeProfileEdit();

    // Refresh profile modal
    if (data.profile) {
      this.profileCache[this.username] = data.profile;
      this.renderUserProfileCard(data.profile);
    } else {
      this.openUserProfile(this.username);
    }
  }

  // ---------------- Friends Management Center ----------------
  openFriendsCenter(defaultTab = "list") {
    if (this.modalFriends) {
      this.modalFriends.style.display = "flex";
      this.modalFriends.classList.add("open");
    }
    this.switchFriendsTab(defaultTab);
    this.fetchFriendList();
  }

  closeFriendsCenter() {
    if (this.modalFriends) {
      this.modalFriends.style.display = "none";
      this.modalFriends.classList.remove("open");
    }
  }

  switchFriendsTab(tabName) {
    const tabs = [
      { btn: this.tabBtnFriendsList, pane: this.paneFriendsList, name: "list" },
      { btn: this.tabBtnFriendRequests, pane: this.paneFriendRequests, name: "requests" },
      { btn: this.tabBtnBlacklist, pane: this.paneBlacklist, name: "blacklist" },
      { btn: this.tabBtnAddFriend, pane: this.paneAddFriend, name: "add" }
    ];

    tabs.forEach(t => {
      const active = t.name === tabName;
      if (t.btn) t.btn.classList.toggle("active", active);
      if (t.pane) {
        t.pane.classList.toggle("active", active);
        t.pane.style.display = active ? "block" : "none";
      }
    });

    if (tabName === "list") {
      this.renderFriendsList(this.friendsData.friends || []);
    } else if (tabName === "requests") {
      this.renderFriendRequests(this.friendsData.pending_requests || []);
    } else if (tabName === "blacklist") {
      this.renderBlacklist(this.friendsData.blacklist || []);
    }
  }

  fetchFriendList() {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.sendMsg("FRIEND_LIST", {});
    }
  }

  onFriendListResp(data) {
    if (!data) return;
    this.friendsData = {
      friends: data.friends || [],
      pending_requests: data.pending_requests || [],
      blacklist: data.blacklist || []
    };

    // Update Badges
    const fCount = this.friendsData.friends.length;
    const reqCount = this.friendsData.pending_requests.length;
    const bCount = this.friendsData.blacklist.length;

    if (this.badgeFriendsCount) this.badgeFriendsCount.textContent = fCount;
    if (this.badgeRequestsCount) {
      this.badgeRequestsCount.textContent = reqCount;
      this.badgeRequestsCount.style.display = reqCount > 0 ? "inline-flex" : "none";
    }
    if (this.badgeBlacklistCount) this.badgeBlacklistCount.textContent = bCount;

    // Header notification badge on friends icon
    if (this.friendsBadge) {
      this.friendsBadge.textContent = reqCount;
      this.friendsBadge.style.display = reqCount > 0 ? "inline-flex" : "none";
    }

    // Re-render whichever tab is currently visible
    if (this.paneFriendsList && this.paneFriendsList.classList.contains("active")) {
      this.renderFriendsList(this.friendsData.friends);
    }
    if (this.paneFriendRequests && this.paneFriendRequests.classList.contains("active")) {
      this.renderFriendRequests(this.friendsData.pending_requests);
    }
    if (this.paneBlacklist && this.paneBlacklist.classList.contains("active")) {
      this.renderBlacklist(this.friendsData.blacklist);
    }
  }

  renderFriendsList(friends) {
    if (!this.friendsListWrap) return;
    this.friendsListWrap.innerHTML = "";

    const filterVal = this.inputFilterFriends ? this.inputFilterFriends.value.trim().toLowerCase() : "";
    let filtered = friends;
    if (filterVal) {
      filtered = friends.filter(f => {
        const u = (f.username || "").toLowerCase();
        const r = (f.remark || "").toLowerCase();
        return u.includes(filterVal) || r.includes(filterVal);
      });
    }

    if (filtered.length === 0) {
      this.friendsListWrap.innerHTML = `
        <div class="empty-state">
          <span>${filterVal ? '没有匹配的好友' : '暂无好友，点击「搜索添加」结交竞技伙伴吧！'}</span>
        </div>
      `;
      return;
    }

    // Sort: Online/In-game/Voice first, Offline last
    const statusWeight = { online: 3, in_game: 2, in_voice: 2, offline: 0 };
    filtered.sort((a, b) => {
      const wa = statusWeight[a.online_status] || 0;
      const wb = statusWeight[b.online_status] || 0;
      if (wa !== wb) return wb - wa;
      return a.username.localeCompare(b.username);
    });

    filtered.forEach(f => {
      const item = document.createElement("div");
      item.className = "friend-item";

      const statusMap = {
        online: { dot: "status-online", label: "在线" },
        in_game: { dot: "status-game", label: "对战中" },
        in_voice: { dot: "status-voice", label: "连麦中" },
        offline: { dot: "status-offline", label: "离线" }
      };
      const sm = statusMap[f.online_status] || statusMap.offline;

      const displayName = f.remark ? `${this.escapeHtml(f.remark)} <small class="text-muted">(${this.escapeHtml(f.username)})</small>` : this.escapeHtml(f.username);

      item.innerHTML = `
        <div class="friend-avatar-wrap clickable-user" title="点击查看主页">
          ${this.renderAvatarHtml(f.avatar, "friend-avatar-img")}
          <span class="friend-status-dot ${sm.dot}"></span>
        </div>
        <div class="friend-info clickable-user" title="点击查看主页">
          <div class="friend-name-line">
            <span class="friend-name">${displayName}</span>
            <span class="friend-status-tag ${sm.dot}">${sm.label}</span>
          </div>
          <div class="friend-bio-line text-xs text-muted">
            ${this.escapeHtml(f.bio || "暂无签名")}
          </div>
        </div>
        <div class="friend-actions">
          <button class="btn btn-xs btn-outline-cyan btn-friend-whisper" title="发起私聊">💬 私聊</button>
          <button class="btn btn-xs btn-outline btn-friend-profile" title="查看个人主页">👤 主页</button>
          <button class="btn btn-xs btn-text text-muted btn-friend-more" title="更多操作">⋯</button>
        </div>
      `;

      // Profile click on avatar or info
      item.querySelectorAll(".clickable-user, .btn-friend-profile").forEach(el => {
        el.addEventListener("click", () => this.openUserProfile(f.username));
      });

      // Whisper
      item.querySelector(".btn-friend-whisper").addEventListener("click", () => {
        this.closeFriendsCenter();
        this.openPrivateChat(f.username);
      });

      // More menu (Remark, Delete, Block)
      item.querySelector(".btn-friend-more").addEventListener("click", (e) => {
        e.stopPropagation();
        this.openUserContextMenu(e, f.username, "player");
      });

      this.friendsListWrap.appendChild(item);
    });
  }

  renderFriendRequests(requests) {
    if (!this.requestsListWrap) return;
    this.requestsListWrap.innerHTML = "";

    if (!requests || requests.length === 0) {
      this.requestsListWrap.innerHTML = `<div class="empty-state"><span>暂无待处理的好友申请</span></div>`;
      return;
    }

    requests.forEach(req => {
      const item = document.createElement("div");
      item.className = "friend-req-item";
      const fromUser = req.from_username || req.from_user || req.username || "";
      const avatar = req.from_avatar || req.avatar || "🦊";
      const verifyMsg = req.verify_msg || req.message || "请求加为好友";
      const ts = req.timestamp || req.created_at || Date.now() / 1000;
      const timeStr = ts ? new Date(ts * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : "刚刚";

      item.innerHTML = `
        <div class="friend-avatar-wrap clickable-user" title="点击查看主页">
          ${this.renderAvatarHtml(avatar, "friend-avatar-img")}
        </div>
        <div class="req-info">
          <div class="req-title">
            <strong class="clickable-user">${this.escapeHtml(fromUser)}</strong>
            <span class="text-xs text-muted">${timeStr}</span>
          </div>
          <div class="req-msg text-xs">附言: "${this.escapeHtml(verifyMsg)}"</div>
        </div>
        <div class="req-actions">
          <button class="btn btn-xs btn-success btn-accept-req">同意</button>
          <button class="btn btn-xs btn-outline btn-reject-req">拒绝</button>
        </div>
      `;

      item.querySelectorAll(".clickable-user").forEach(el => {
        el.addEventListener("click", () => this.openUserProfile(fromUser));
      });

      item.querySelector(".btn-accept-req").addEventListener("click", () => {
        this.respondFriendRequest(fromUser, "agree");
      });
      item.querySelector(".btn-reject-req").addEventListener("click", () => {
        this.respondFriendRequest(fromUser, "reject");
      });

      this.requestsListWrap.appendChild(item);
    });
  }

  renderBlacklist(blacklist) {
    if (!this.blacklistWrap) return;
    this.blacklistWrap.innerHTML = "";

    if (!blacklist || blacklist.length === 0) {
      this.blacklistWrap.innerHTML = `<div class="empty-state"><span>黑名单为空</span></div>`;
      return;
    }

    blacklist.forEach(b => {
      const item = document.createElement("div");
      item.className = "blacklist-item";
      const username = b.username || b;

      item.innerHTML = `
        <div class="b-left">
          <span class="b-avatar">🚫</span>
          <strong>${this.escapeHtml(username)}</strong>
        </div>
        <button class="btn btn-xs btn-outline btn-unblock-act">移出黑名单</button>
      `;

      item.querySelector(".btn-unblock-act").addEventListener("click", () => {
        this.unblockUser(username);
      });

      this.blacklistWrap.appendChild(item);
    });
  }

  searchUser(query) {
    if (!this.searchUserResultBox) return;
    const cleanQuery = (query || "").trim();
    if (!cleanQuery) {
      this.searchUserResultBox.innerHTML = `<div class="empty-state text-muted"><span>请输入玩家账号或昵称</span></div>`;
      return;
    }
    if (cleanQuery.toLowerCase() === (this.username || "").toLowerCase()) {
      this.searchUserResultBox.innerHTML = `<div class="empty-state text-muted"><span>不能添加自己为好友哦~</span></div>`;
      return;
    }

    // Display querying placeholder
    this.searchUserResultBox.innerHTML = `<div class="text-sm text-center py-4">正在全服检索玩家 [${this.escapeHtml(cleanQuery)}]...</div>`;

    // Fetch user profile with both username and target query parameters
    fetch(`/api/user/profile?username=${encodeURIComponent(cleanQuery)}&target=${encodeURIComponent(cleanQuery)}&requester=${encodeURIComponent(this.username || '')}`, {
      headers: { "Authorization": `Bearer ${this.token}` }
    })
      .then(res => res.json().then(data => ({ ok: res.ok, data })))
      .then(({ ok, data }) => {
        const p = (data && data.profile) ? data.profile : data;
        if (!ok || !p || p.error || p.detail || !p.username) {
          const reason = (data && (data.detail || data.message)) || `未找到账号或昵称为 [${cleanQuery}] 的玩家`;
          this.searchUserResultBox.innerHTML = `<div class="empty-state"><span>${this.escapeHtml(reason)}</span></div>`;
          return;
        }

        const targetUser = p.username;
        const isFriend = (this.friendsData.friends || []).some(f => (f.username || "").toLowerCase() === targetUser.toLowerCase());
        const isBlocked = (this.friendsData.blacklist || []).some(b => (b.username || b || "").toLowerCase() === targetUser.toLowerCase());

        this.searchUserResultBox.innerHTML = `
          <div class="search-result-card glass-card">
            <div class="s-card-top">
              <div class="friend-avatar-wrap clickable-user" title="点击查看主页">
                ${this.renderAvatarHtml(p.avatar, "friend-avatar-img")}
              </div>
              <div class="s-card-meta">
                <div class="s-card-name clickable-user">
                  <strong>${this.escapeHtml(targetUser)}</strong>
                  <span class="badge badge-xs">${p.role === 'spectator' ? '观战' : '选手'}</span>
                </div>
                <div class="text-xs text-muted">${this.escapeHtml(p.bio || "暂无签名")}</div>
              </div>
            </div>
            <div class="s-card-footer">
              <button class="btn btn-xs btn-outline btn-view-s-profile">查看主页</button>
              ${isFriend ? '<span class="badge badge-xs badge-success">已是好友</span>' : (isBlocked ? '<span class="badge badge-xs badge-rose">已在黑名单</span>' : '<button class="btn btn-xs btn-primary btn-add-s-friend">+ 添加好友</button>')}
            </div>
          </div>
        `;

        this.searchUserResultBox.querySelectorAll(".clickable-user, .btn-view-s-profile").forEach(el => {
          el.addEventListener("click", () => this.openUserProfile(targetUser));
        });

        const btnAdd = this.searchUserResultBox.querySelector(".btn-add-s-friend");
        if (btnAdd) {
          btnAdd.addEventListener("click", () => {
            this.sendFriendRequest(targetUser);
          });
        }
      })
      .catch(err => {
        this.searchUserResultBox.innerHTML = `<div class="empty-state text-rose"><span>搜索失败: ${err.message}</span></div>`;
      });
  }

  sendFriendRequest(targetUsername, verifyMsg = "交个朋友，一起开黑答题吧！") {
    const target = (targetUsername || "").trim();
    if (!target) {
      this.showToast("目标玩家不存在", "warning");
      return;
    }
    if (target.toLowerCase() === (this.username || "").toLowerCase()) {
      this.showToast("不能添加自己为好友", "warning");
      return;
    }
    if ((this.friendsData.friends || []).some(f => (f.username || "").toLowerCase() === target.toLowerCase())) {
      this.showToast("对方已经是你的好友", "warning");
      return;
    }

    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.sendMsg("FRIEND_REQUEST", {
        target_username: target,
        to_username: target,
        verify_msg: verifyMsg
      });
    } else {
      fetch("/api/friends/request", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "Authorization": `Bearer ${this.token}`
        },
        body: JSON.stringify({
          from_username: this.username,
          to_username: target,
          target_username: target,
          message: verifyMsg
        })
      })
        .then(res => res.json().then(data => ({ ok: res.ok, data })))
        .then(({ ok, data }) => {
          if (ok) {
            this.onFriendRequestResp(data);
          } else {
            const detail = data.detail || data.message || "发送申请失败";
            if (detail.includes("已经") && detail.includes("好友")) {
              this.showToast("对方已经是你的好友", "warning");
            } else if (detail.includes("已发送") || detail.includes("重复")) {
              this.showToast("已发送过申请", "warning");
            } else {
              this.showToast(detail, "warning");
            }
          }
        })
        .catch(err => {
          this.showToast(`发送申请失败: ${err.message}`, "warning");
        });
    }
  }

  promptAddFriend(targetUsername) {
    if (!targetUsername) return;
    this.sendFriendRequest(targetUsername);
  }

  closeAddFriendPrompt() {
    this.targetAddFriendUser = null;
    if (this.modalAddFriendPrompt) {
      this.modalAddFriendPrompt.style.display = "none";
      this.modalAddFriendPrompt.classList.remove("open");
    }
  }

  confirmSendFriendRequest() {
    if (!this.targetAddFriendUser) return;
    const msg = this.inputFriendVerifyMsg ? this.inputFriendVerifyMsg.value.trim() : "";
    this.sendFriendRequest(this.targetAddFriendUser, msg);
    this.closeAddFriendPrompt();
  }

  onFriendRequestResp(data) {
    this.showToast(data.message || "好友申请已发送", "success");
    this.fetchFriendList();
    if (this.activeProfileUsername) {
      this.openUserProfile(this.activeProfileUsername);
    }
  }

  onFriendRequestNotify(data) {
    this.playSuccessSound();
    const fromUser = data.from_username || data.from_user || data.username || "神秘玩家";
    this.showToast(`📩 收到来自 [${fromUser}] 的好友申请！`, "info");

    this.addNotification({
      type: "friend_request",
      title: "新好友申请",
      content: `[${fromUser}] 申请加您为好友: "${data.verify_msg || data.message || ''}"`,
      action: () => this.openFriendsCenter("requests")
    });

    this.fetchFriendList();
  }

  respondFriendRequest(fromUser, action) {
    this.sendMsg("FRIEND_RESPOND", {
      from_username: fromUser,
      from_user: fromUser,
      action: action
    });
  }

  onFriendRespondResp(data) {
    const actionName = (data.action === "reject" || data.action === "refuse") ? "已拒绝好友申请" : "已同意好友申请，双方成为好友！";
    this.showToast(data.message || actionName, "success");
    this.fetchFriendList();
    if (this.activeProfileUsername) {
      this.openUserProfile(this.activeProfileUsername);
    }
  }

  deleteFriend(targetUsername) {
    if (!confirm(`确定要解除与 [${targetUsername}] 的好友关系吗？解除后双方好友列表将同时移除。`)) {
      return;
    }
    this.sendMsg("FRIEND_DELETE", {
      target_username: targetUsername
    });
  }

  onFriendDeleteResp(data) {
    this.showToast(data.message || "已成功删除好友", "info");
    this.fetchFriendList();
    if (this.activeProfileUsername) {
      this.openUserProfile(this.activeProfileUsername);
    }
  }

  blockUser(targetUsername) {
    if (!confirm(`确定要拉黑玩家 [${targetUsername}] 吗？拉黑后将自动解除好友关系，并拦截其私聊、好友申请与进房邀请。`)) {
      return;
    }
    this.sendMsg("FRIEND_BLOCK", {
      target_username: targetUsername
    });
  }

  onFriendBlockResp(data) {
    this.showToast(data.message || "已将玩家加入黑名单", "warning");
    this.fetchFriendList();
    if (this.activeProfileUsername) {
      this.openUserProfile(this.activeProfileUsername);
    }
  }

  unblockUser(targetUsername) {
    this.sendMsg("FRIEND_UNBLOCK", {
      target_username: targetUsername
    });
  }

  onFriendUnblockResp(data) {
    this.showToast(data.message || "已成功移出黑名单", "success");
    this.fetchFriendList();
    if (this.activeProfileUsername) {
      this.openUserProfile(this.activeProfileUsername);
    }
  }

  promptEditRemark(targetUsername, currentRemark = "") {
    this.targetRemarkUser = targetUsername;
    if (this.lblRemarkTargetName) {
      this.lblRemarkTargetName.textContent = targetUsername;
    }
    if (this.inputFriendRemarkVal) {
      this.inputFriendRemarkVal.value = currentRemark;
    }
    if (this.modalRemarkPrompt) {
      this.modalRemarkPrompt.style.display = "flex";
      this.modalRemarkPrompt.classList.add("open");
    }
  }

  closeRemarkPrompt() {
    this.targetRemarkUser = null;
    if (this.modalRemarkPrompt) {
      this.modalRemarkPrompt.style.display = "none";
      this.modalRemarkPrompt.classList.remove("open");
    }
  }

  confirmSaveRemark() {
    if (!this.targetRemarkUser) return;
    const remark = this.inputFriendRemarkVal ? this.inputFriendRemarkVal.value.trim() : "";
    this.sendMsg("FRIEND_REMARK", {
      friend_username: this.targetRemarkUser,
      remark: remark
    });
    this.closeRemarkPrompt();
  }

  onFriendRemarkResp(data) {
    this.showToast("好友备注已更新", "success");
    this.fetchFriendList();
    if (this.activeProfileUsername) {
      this.openUserProfile(this.activeProfileUsername);
    }
  }

  // ---------------- Room Invite & Online State ----------------
  openRoomInviteModal() {
    if (!this.currentRoom || !this.currentRoom.id) {
      this.showToast("您当前不在任何房间中，请先创建或加入房间", "warning");
      return;
    }

    if (!this.roomInviteList) return;
    this.roomInviteList.innerHTML = "";

    const onlineFriends = (this.friendsData.friends || []).filter(f => f.online_status !== "offline");

    if (onlineFriends.length === 0) {
      this.roomInviteList.innerHTML = `
        <div class="empty-state text-center py-6">
          <span>暂无在线好友可供邀请</span>
        </div>
      `;
    } else {
      onlineFriends.forEach(f => {
        const item = document.createElement("div");
        item.className = "room-invite-item";

        item.innerHTML = `
          <div class="inv-left">
            ${this.renderAvatarHtml(f.avatar, "friend-avatar-img")}
            <div>
              <strong>${this.escapeHtml(f.remark ? `${f.remark} (${f.username})` : f.username)}</strong>
              <div class="text-xs text-emerald">${f.online_status === 'in_game' ? '对战中' : '在线空闲'}</div>
            </div>
          </div>
          <button class="btn btn-xs btn-primary btn-do-invite">邀请进房</button>
        `;

        item.querySelector(".btn-do-invite").addEventListener("click", () => {
          this.sendRoomInvite(f.username);
          item.querySelector(".btn-do-invite").disabled = true;
          item.querySelector(".btn-do-invite").textContent = "已邀请";
        });

        this.roomInviteList.appendChild(item);
      });
    }

    if (this.modalRoomInvite) {
      this.modalRoomInvite.style.display = "flex";
      this.modalRoomInvite.classList.add("open");
    }
  }

  closeRoomInviteModal() {
    if (this.modalRoomInvite) {
      this.modalRoomInvite.style.display = "none";
      this.modalRoomInvite.classList.remove("open");
    }
  }

  sendRoomInvite(friendUsername) {
    if (!this.currentRoom) return;
    this.sendMsg("ROOM_INVITE", {
      friend_username: friendUsername,
      room_id: this.currentRoom.id
    });
  }

  onRoomInviteResp(data) {
    this.showToast(data.message || "进房邀请已发送！", "success");
  }

  onRoomInviteNotify(data) {
    this.playSuccessSound();
    this.pendingInviteRoomId = data.room_id;

    if (this.lblInviteSenderText) {
      this.lblInviteSenderText.textContent = `[${data.from_username}] 邀请您加入对战房间`;
    }
    if (this.lblInviteRoomInfo) {
      this.lblInviteRoomInfo.textContent = `房间: ${data.room_name || '#' + data.room_id}`;
    }

    if (this.modalInviteNotice) {
      this.modalInviteNotice.style.display = "flex";
      this.modalInviteNotice.classList.add("open");
    }

    this.addNotification({
      type: "room_invite",
      title: "对战邀请",
      content: `[${data.from_username}] 邀请您加入房间 [${data.room_name || data.room_id}]`,
      action: () => {
        this.joinRoom(data.room_id);
      }
    });
  }

  acceptRoomInvite() {
    if (this.pendingInviteRoomId) {
      const rid = this.pendingInviteRoomId;
      this.declineRoomInvite();
      this.joinRoom(rid);
    }
  }

  declineRoomInvite() {
    this.pendingInviteRoomId = null;
    if (this.modalInviteNotice) {
      this.modalInviteNotice.style.display = "none";
      this.modalInviteNotice.classList.remove("open");
    }
  }

  onUserStatusChange(data) {
    const username = data.username;
    const newStatus = data.online_status;
    const roomInfo = data.current_room;

    // Update in friends list cache
    const f = (this.friendsData.friends || []).find(x => x.username === username);
    if (f) {
      f.online_status = newStatus;
      f.current_room = roomInfo;
      if (this.paneFriendsList && this.paneFriendsList.classList.contains("active")) {
        this.renderFriendsList(this.friendsData.friends);
      }
    }

    // Update in active profile modal if viewing this user
    if (this.activeProfileUsername === username && this.modalUserProfile && this.modalUserProfile.classList.contains("open")) {
      if (this.profileCache[username]) {
        this.profileCache[username].online_status = newStatus;
        this.profileCache[username].current_room = roomInfo;
        this.renderUserProfileCard(this.profileCache[username]);
      }
    }
  }

  // ---------------- Private Chat & Message History ----------------
  openPrivateChat(targetUsername) {
    if (!targetUsername) return;
    this.switchConversation("private", targetUsername);
    if (this.currentViewMode !== "chat") {
      this.applyViewMode("chat");
    }
  }

  onChatHistoryResp(data) {
    const targetUser = data.target_user;
    const history = data.history || [];
    const convKey = `private:${targetUser}`;

    // Normalize history format
    const formatted = history.map(item => ({
      from: item.from,
      to: item.to,
      content: item.content,
      msg_type: item.msg_type || "text",
      timestamp: item.timestamp,
      isSelf: item.from === this.username
    }));

    this.convMessages[convKey] = formatted;

    if (this.activeConv.type === "private" && this.activeConv.targetUser === targetUser) {
      this.renderCurrentConversationMessages();
    }
  }

  // ---------------- Notification Aggregator Center ----------------
  openNotificationCenter() {
    if (this.modalNotificationCenter) {
      this.modalNotificationCenter.style.display = "flex";
      this.modalNotificationCenter.classList.add("open");
    }
    this.renderNotifications();
  }

  closeNotificationCenter() {
    if (this.modalNotificationCenter) {
      this.modalNotificationCenter.style.display = "none";
      this.modalNotificationCenter.classList.remove("open");
    }
  }

  addNotification(notif) {
    const item = {
      id: `notif-${Date.now()}-${Math.random().toString(36).substring(2, 6)}`,
      time: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
      read: false,
      ...notif
    };
    this.notifications.unshift(item);
    if (this.notifications.length > 50) this.notifications.pop();
    this.updateNotifBadge();
    if (this.modalNotificationCenter && this.modalNotificationCenter.classList.contains("open")) {
      this.renderNotifications();
    }
  }

  updateNotifBadge() {
    const unreadCount = this.notifications.filter(n => !n.read).length;
    if (this.notifBadge) {
      this.notifBadge.textContent = unreadCount;
      this.notifBadge.style.display = unreadCount > 0 ? "inline-flex" : "none";
    }
    if (this.lblNotifSummary) {
      this.lblNotifSummary.textContent = unreadCount > 0 ? `有 ${unreadCount} 条新动态提醒` : "所有通知已读";
    }
  }

  renderNotifications() {
    if (!this.notifItemsList) return;
    this.notifItemsList.innerHTML = "";

    if (this.notifications.length === 0) {
      this.notifItemsList.innerHTML = `<div class="empty-state"><span>暂无任何动态通知</span></div>`;
      return;
    }

    this.notifications.forEach(n => {
      const card = document.createElement("div");
      card.className = `notif-item-card ${n.read ? 'read' : 'unread'}`;

      const iconMap = {
        friend_request: "👥",
        room_invite: "🎮",
        whisper: "💬",
        system: "🔔"
      };
      const icon = iconMap[n.type] || "🔔";

      card.innerHTML = `
        <div class="n-card-icon">${icon}</div>
        <div class="n-card-content">
          <div class="n-card-title">
            <span>${this.escapeHtml(n.title)}</span>
            <span class="n-card-time">${n.time}</span>
          </div>
          <div class="n-card-desc">${this.escapeHtml(n.content)}</div>
        </div>
      `;

      if (n.action) {
        card.style.cursor = "pointer";
        card.addEventListener("click", () => {
          n.read = true;
          this.updateNotifBadge();
          this.closeNotificationCenter();
          n.action();
        });
      } else {
        card.addEventListener("click", () => {
          n.read = true;
          this.updateNotifBadge();
          card.classList.remove("unread");
          card.classList.add("read");
        });
      }

      this.notifItemsList.appendChild(card);
    });
  }

  markAllNotifsRead() {
    this.notifications.forEach(n => n.read = true);
    this.updateNotifBadge();
    this.renderNotifications();
    this.showToast("已将全部通知标为已读", "info");
  }

}

// Instantiate on DOM load
window.addEventListener("DOMContentLoaded", () => {
  window.arenaApp = new GameArenaApp();
});
