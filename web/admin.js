/**
 * ArenaX Standalone Admin Portal Controller (admin.js)
 * High-responsiveness independent operational dashboard for Rooms, Channels, and DFA Censorship.
 */

class StandaloneAdminApp {
  constructor() {
    this.currentView = "viewOverview";
    this.allLexiconWords = [];
    this.currentLexiconCat = "all";
    this.selectedFileToImport = null;
    this.autoPollInterval = null;
    this.adminToken = sessionStorage.getItem("arenax_admin_token") || localStorage.getItem("arenax_admin_token") || "";

    this.initElements();
    this.bindEvents();

    if (!this.adminToken) {
      this.showAuthModal();
    } else {
      this.verifyAuth();
    }
  }

  async apiFetch(url, options = {}) {
    if (!options.headers) options.headers = {};
    if (this.adminToken) {
      options.headers["Authorization"] = `Bearer ${this.adminToken}`;
      options.headers["X-Admin-Token"] = this.adminToken;
    }
    const res = await fetch(url, options);
    if (res.status === 401 && !url.includes("/login")) {
      this.showAuthModal("管理员安全凭证已过期或未授权，请重新登录");
      throw new Error("Unauthorized");
    }
    return res;
  }

  initElements() {
    // Authentication & Logout
    this.btnAdminLogout = document.getElementById("btnAdminLogout");
    this.adminAuthModal = document.getElementById("adminAuthModal");
    this.authPasswordInput = document.getElementById("authPasswordInput");
    this.btnAuthLogin = document.getElementById("btnAuthLogin");
    this.authAlertBanner = document.getElementById("authAlertBanner");

    // Navigation
    this.navItems = document.querySelectorAll(".nav-item");
    this.adminViews = document.querySelectorAll(".admin-view");
    this.currentViewTitle = document.getElementById("currentViewTitle");
    this.currentViewDesc = document.getElementById("currentViewDesc");

    // Overview Stats
    this.statOnlineUsersVal = document.getElementById("statOnlineUsersVal");
    this.statRoomsVal = document.getElementById("statRoomsVal");
    this.statViolationsVal = document.getElementById("statViolationsVal");
    this.statWordsVal = document.getElementById("statWordsVal");
    this.sideBadgeRooms = document.getElementById("sideBadgeRooms");
    this.sideBadgeMuted = document.getElementById("sideBadgeMuted");
    this.sideBadgeWords = document.getElementById("sideBadgeWords");
    this.sideBadgeViolations = document.getElementById("sideBadgeViolations");
    this.overviewModeBadge = document.getElementById("overviewModeBadge");
    this.overviewCheckedCount = document.getElementById("overviewCheckedCount");
    this.overviewMaskedCount = document.getElementById("overviewMaskedCount");
    this.overviewBlockedCount = document.getElementById("overviewBlockedCount");
    this.overviewTrieNodes = document.getElementById("overviewTrieNodes");
    this.overviewCategoryBars = document.getElementById("overviewCategoryBars");

    // Rooms
    this.adminRoomsTableBody = document.getElementById("adminRoomsTableBody");
    this.roomsCountHeaderBadge = document.getElementById("roomsCountHeaderBadge");
    this.chkAutoPollRooms = document.getElementById("chkAutoPollRooms");
    this.btnRefreshRoomsTable = document.getElementById("btnRefreshRoomsTable");

    // Quick & Full Broadcast
    this.quickBroadcastText = document.getElementById("quickBroadcastText");
    this.btnQuickSendBroadcast = document.getElementById("btnQuickSendBroadcast");

    // Mute
    this.muteTargetUser = document.getElementById("muteTargetUser");
    this.muteDurationSelect = document.getElementById("muteDurationSelect");
    this.btnExecuteMute = document.getElementById("btnExecuteMute");
    this.btnExecuteUnmute = document.getElementById("btnExecuteUnmute");
    this.mutedCountBadge = document.getElementById("mutedCountBadge");
    this.btnRefreshMutedList = document.getElementById("btnRefreshMutedList");
    this.mutedUsersContainer = document.getElementById("mutedUsersContainer");

    // Policy & Sandbox
    this.policyCurrentBadge = document.getElementById("policyCurrentBadge");
    this.standaloneSandboxText = document.getElementById("standaloneSandboxText");
    this.btnExecuteSandbox = document.getElementById("btnExecuteSandbox");
    this.btnClearSandbox = document.getElementById("btnClearSandbox");
    this.standaloneSandboxResult = document.getElementById("standaloneSandboxResult");
    this.standaloneHitWords = document.getElementById("standaloneHitWords");
    this.standaloneHitCats = document.getElementById("standaloneHitCats");
    this.standaloneFilteredText = document.getElementById("standaloneFilteredText");
    this.standaloneLatency = document.getElementById("standaloneLatency");

    // Lexicon
    this.lexiconTotalCountBadge = document.getElementById("lexiconTotalCountBadge");
    this.lexiconSearchInput = document.getElementById("lexiconSearchInput");
    this.newWordTextInput = document.getElementById("newWordTextInput");
    this.newWordCatSelect = document.getElementById("newWordCatSelect");
    this.btnAddNewWord = document.getElementById("btnAddNewWord");
    this.lexiconChipsContainerStandalone = document.getElementById("lexiconChipsContainerStandalone");
    this.btnOpenImportModal = document.getElementById("btnOpenImportModal");

    // Batch Import Modal
    this.modalBatchImport = document.getElementById("modalBatchImport");
    this.btnCloseBatchImport = document.getElementById("btnCloseBatchImport");
    this.btnCancelBatchImport = document.getElementById("btnCancelBatchImport");
    this.btnSubmitBatchImport = document.getElementById("btnSubmitBatchImport");
    this.fileDropZone = document.getElementById("fileDropZone");
    this.fileUploadInput = document.getElementById("fileUploadInput");
    this.dropZoneText = document.getElementById("dropZoneText");
    this.importTextarea = document.getElementById("importTextarea");
    this.importDefaultCategory = document.getElementById("importDefaultCategory");

    // Audit Stream
    this.auditStreamCountBadge = document.getElementById("auditStreamCountBadge");
    this.chkAutoPollAudit = document.getElementById("chkAutoPollAudit");
    this.btnRefreshAuditLogs = document.getElementById("btnRefreshAuditLogs");
    this.auditLogsTableBody = document.getElementById("auditLogsTableBody");

    // Questions elements
    this.sideBadgeQuestions = document.getElementById("sideBadgeQuestions");
    this.questionsTableBody = document.getElementById("questionsTableBody");
    this.btnOpenAddQuestionModal = document.getElementById("btnOpenAddQuestionModal");
    this.btnOpenImportQuestionsModal = document.getElementById("btnOpenImportQuestionsModal");
    this.btnRefreshQuestionsTable = document.getElementById("btnRefreshQuestionsTable");
    this.modalAddQuestion = document.getElementById("modalAddQuestion");
    this.btnCloseAddQuestion = document.getElementById("btnCloseAddQuestion");
    this.btnCancelAddQuestion = document.getElementById("btnCancelAddQuestion");
    this.btnSubmitAddQuestion = document.getElementById("btnSubmitAddQuestion");
    this.modalImportQuestions = document.getElementById("modalImportQuestions");
    this.btnCloseImportQuestions = document.getElementById("btnCloseImportQuestions");
    this.btnCancelImportQuestions = document.getElementById("btnCancelImportQuestions");
    this.btnSubmitImportQuestions = document.getElementById("btnSubmitImportQuestions");

    // Firewall elements
    this.sideBadgeBannedIps = document.getElementById("sideBadgeBannedIps");
    this.firewallTableBody = document.getElementById("firewallTableBody");
    this.banIpInput = document.getElementById("banIpInput");
    this.btnExecuteBanIp = document.getElementById("btnExecuteBanIp");

    // Rate Limiting elements
    this.btnSaveRateLimit = document.getElementById("btnSaveRateLimit");

    // Global Refresh
    this.btnAdminGlobalRefresh = document.getElementById("btnAdminGlobalRefresh");
  }

  bindEvents() {
    // Auth events
    if (this.btnAuthLogin) {
      this.btnAuthLogin.addEventListener("click", () => this.handleAuthLogin());
    }
    if (this.authPasswordInput) {
      this.authPasswordInput.addEventListener("keydown", (e) => {
        if (e.key === "Enter") this.handleAuthLogin();
      });
    }
    if (this.btnAdminLogout) {
      this.btnAdminLogout.addEventListener("click", () => this.handleAuthLogout());
    }

    // Questions events
    if (this.btnOpenAddQuestionModal) {
      this.btnOpenAddQuestionModal.addEventListener("click", () => {
        if (this.modalAddQuestion) this.modalAddQuestion.style.display = "flex";
      });
    }
    if (this.btnCloseAddQuestion) {
      this.btnCloseAddQuestion.addEventListener("click", () => {
        if (this.modalAddQuestion) this.modalAddQuestion.style.display = "none";
      });
    }
    if (this.btnCancelAddQuestion) {
      this.btnCancelAddQuestion.addEventListener("click", () => {
        if (this.modalAddQuestion) this.modalAddQuestion.style.display = "none";
      });
    }
    if (this.btnSubmitAddQuestion) {
      this.btnSubmitAddQuestion.addEventListener("click", () => this.executeAddQuestion());
    }
    if (this.btnOpenImportQuestionsModal) {
      this.btnOpenImportQuestionsModal.addEventListener("click", () => {
        if (this.modalImportQuestions) this.modalImportQuestions.style.display = "flex";
      });
    }
    if (this.btnCloseImportQuestions) {
      this.btnCloseImportQuestions.addEventListener("click", () => {
        if (this.modalImportQuestions) this.modalImportQuestions.style.display = "none";
      });
    }
    if (this.btnCancelImportQuestions) {
      this.btnCancelImportQuestions.addEventListener("click", () => {
        if (this.modalImportQuestions) this.modalImportQuestions.style.display = "none";
      });
    }
    if (this.btnSubmitImportQuestions) {
      this.btnSubmitImportQuestions.addEventListener("click", () => this.executeImportQuestions());
    }
    if (this.btnRefreshQuestionsTable) {
      this.btnRefreshQuestionsTable.addEventListener("click", () => this.fetchQuestions());
    }

    // Firewall events
    if (this.btnExecuteBanIp) {
      this.btnExecuteBanIp.addEventListener("click", () => this.executeBanIp());
    }

    // Rate Limiting events
    if (this.btnSaveRateLimit) {
      this.btnSaveRateLimit.addEventListener("click", () => this.executeSaveRateLimit());
    }

    // Navigation items
    this.navItems.forEach(item => {
      item.addEventListener("click", () => {
        this.switchView(item.dataset.view);
      });
    });

    // Global Refresh
    if (this.btnAdminGlobalRefresh) {
      this.btnAdminGlobalRefresh.addEventListener("click", () => {
        this.refreshAllData();
        this.showToast("已刷新全量控制台数据", "info");
      });
    }

    // Quick Broadcast
    if (this.btnQuickSendBroadcast) {
      this.btnQuickSendBroadcast.addEventListener("click", () => this.sendBroadcast());
    }

    // Refresh Rooms Table
    if (this.btnRefreshRoomsTable) {
      this.btnRefreshRoomsTable.addEventListener("click", () => this.fetchRooms());
    }

    // Mute Actions
    if (this.btnExecuteMute) {
      this.btnExecuteMute.addEventListener("click", () => this.executeMute());
    }
    if (this.btnExecuteUnmute) {
      this.btnExecuteUnmute.addEventListener("click", () => this.executeUnmute());
    }
    if (this.btnRefreshMutedList) {
      this.btnRefreshMutedList.addEventListener("click", () => this.fetchMutedUsers());
    }

    // Policy cards
    document.querySelectorAll(".policy-card").forEach(card => {
      card.addEventListener("click", () => {
        this.setPolicyMode(card.dataset.mode);
      });
    });

    // Sandbox
    if (this.btnExecuteSandbox) {
      this.btnExecuteSandbox.addEventListener("click", () => this.runSandbox());
    }
    if (this.btnClearSandbox) {
      this.btnClearSandbox.addEventListener("click", () => {
        this.standaloneSandboxText.value = "";
        this.standaloneSandboxResult.style.display = "none";
      });
    }

    // Lexicon Category Pills
    document.querySelectorAll("#lexiconCatsFilterBar .cat-pill").forEach(pill => {
      pill.addEventListener("click", () => {
        document.querySelectorAll("#lexiconCatsFilterBar .cat-pill").forEach(p => p.classList.remove("active"));
        pill.classList.add("active");
        this.currentLexiconCat = pill.dataset.cat;
        this.filterAndRenderLexicon();
      });
    });

    // Lexicon Search
    if (this.lexiconSearchInput) {
      this.lexiconSearchInput.addEventListener("input", () => this.filterAndRenderLexicon());
    }

    // Add New Word
    if (this.btnAddNewWord) {
      this.btnAddNewWord.addEventListener("click", () => this.addNewWord());
    }

    // Batch Import Modal Toggle
    if (this.btnOpenImportModal) {
      this.btnOpenImportModal.addEventListener("click", () => this.openImportModal());
    }
    if (this.btnCloseBatchImport) {
      this.btnCloseBatchImport.addEventListener("click", () => this.closeImportModal());
    }
    if (this.btnCancelBatchImport) {
      this.btnCancelBatchImport.addEventListener("click", () => this.closeImportModal());
    }
    if (this.modalBatchImport) {
      this.modalBatchImport.addEventListener("click", (e) => {
        if (e.target === this.modalBatchImport) this.closeImportModal();
      });
    }

    // File Drag & Drop
    if (this.fileDropZone) {
      this.fileDropZone.addEventListener("click", () => this.fileUploadInput.click());
      this.fileDropZone.addEventListener("dragover", (e) => {
        e.preventDefault();
        this.fileDropZone.classList.add("dragover");
      });
      this.fileDropZone.addEventListener("dragleave", () => {
        this.fileDropZone.classList.remove("dragover");
      });
      this.fileDropZone.addEventListener("drop", (e) => {
        e.preventDefault();
        this.fileDropZone.classList.remove("dragover");
        if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
          this.handleSelectedFile(e.dataTransfer.files[0]);
        }
      });
    }
    if (this.fileUploadInput) {
      this.fileUploadInput.addEventListener("change", (e) => {
        if (e.target.files && e.target.files.length > 0) {
          this.handleSelectedFile(e.target.files[0]);
        }
      });
    }

    // Submit Batch Import
    if (this.btnSubmitBatchImport) {
      this.btnSubmitBatchImport.addEventListener("click", () => this.submitBatchImport());
    }

    // Audit Stream Refresh
    if (this.btnRefreshAuditLogs) {
      this.btnRefreshAuditLogs.addEventListener("click", () => this.fetchAuditLogs());
    }
  }

  switchView(viewId) {
    this.currentView = viewId;
    this.navItems.forEach(item => {
      item.classList.toggle("active", item.dataset.view === viewId);
    });
    this.adminViews.forEach(view => {
      view.classList.toggle("active", view.id === viewId);
    });

    const titles = {
      viewOverview: { title: "系统运行总览", desc: "实时监控服务器并发、房间拓扑与安全合规状态" },
      viewRooms: { title: "房间与频道监管", desc: "查看在线房间结构、角色分配、强制解散及违规踢出" },
      viewMute: { title: "用户禁言管制", desc: "精确设置违规用户禁言时长，实时黑名单倒计时监控" },
      viewCensorPolicy: { title: "内容审查策略 & 沙箱", desc: "切换 MASK / BLOCK / AUDIT 处置策略，运行 DFA 实时诊断沙箱" },
      viewLexicon: { title: "中国敏感词库管理", desc: "多分类全景词典维护、词条搜索、单条新增及 TXT/JSON 批量导入" },
      viewAuditLogs: { title: "违规拦截审计流", desc: "全服敏感词违规发言实时抓取归档与合规追溯" },
      viewQuestions: { title: "抢答题库管理", desc: "在线动态管理计算机网络与分布式系统考题，支持热更新与批量导入" },
      viewFirewall: { title: "网络层防火墙", desc: "阻断恶意扫描与 DoS 攻击 IP，在 TCP 传输层直接熔断连接" },
      viewRateLimit: { title: "令牌桶限流防刷", desc: "基于 Token Bucket 流量整形算法保护服务器稳定性，超频自动禁言" }
    };

    if (titles[viewId]) {
      this.currentViewTitle.textContent = titles[viewId].title;
      this.currentViewDesc.textContent = titles[viewId].desc;
    }

    this.refreshViewData(viewId);
  }

  refreshViewData(viewId) {
    if (viewId === "viewOverview") {
      this.fetchStats();
      this.fetchRooms();
    } else if (viewId === "viewRooms") {
      this.fetchRooms();
    } else if (viewId === "viewMute") {
      this.fetchMutedUsers();
    } else if (viewId === "viewCensorPolicy") {
      this.fetchStats();
    } else if (viewId === "viewLexicon") {
      this.fetchLexicon();
    } else if (viewId === "viewAuditLogs") {
      this.fetchAuditLogs();
    } else if (viewId === "viewQuestions") {
      this.fetchQuestions();
    } else if (viewId === "viewFirewall") {
      this.fetchFirewallIps();
    } else if (viewId === "viewRateLimit") {
      this.fetchRateLimit();
    }
  }

  refreshAllData() {
    this.fetchStats();
    this.fetchRooms();
    this.fetchMutedUsers();
    this.fetchLexicon();
    this.fetchAuditLogs();
    this.fetchQuestions();
    this.fetchFirewallIps();
    this.fetchRateLimit();
  }

  startAutoPoll() {
    if (this.autoPollInterval) clearInterval(this.autoPollInterval);
    this.autoPollInterval = setInterval(() => {
      if (this.currentView === "viewOverview") {
        this.fetchStats(false);
      } else if (this.currentView === "viewRooms" && this.chkAutoPollRooms && this.chkAutoPollRooms.checked) {
        this.fetchRooms(false);
      } else if (this.currentView === "viewAuditLogs" && this.chkAutoPollAudit && this.chkAutoPollAudit.checked) {
        this.fetchAuditLogs(false);
      }
    }, 3000);
  }

  // ---------------- 1. Stats & Health ----------------
  async fetchStats(showErrorToast = true) {
    try {
      const res = await this.apiFetch("/api/admin/censor/stats");
      const data = await res.json();
      const s = data.stats || {};

      this.statViolationsVal.textContent = s.violations_detected || 0;
      this.statWordsVal.textContent = s.total_words || 0;
      this.sideBadgeWords.textContent = s.total_words || 0;
      this.sideBadgeViolations.textContent = s.violations_detected || 0;
      this.lexiconTotalCountBadge.textContent = `${s.total_words || 0} 词条`;

      const mode = s.mode || "mask";
      const modeZh = mode === "mask" ? "MASK 掩码替换" : (mode === "block" ? "BLOCK 直接阻断" : "AUDIT 仅审计");
      this.overviewModeBadge.textContent = `模式: ${modeZh}`;
      this.policyCurrentBadge.textContent = `当前模式: ${mode.toUpperCase()}`;

      // Update policy cards selected state
      document.querySelectorAll(".policy-card").forEach(c => {
        c.classList.toggle("selected", c.dataset.mode === mode);
      });

      this.overviewCheckedCount.textContent = s.total_checked || 0;
      this.overviewMaskedCount.textContent = s.masked_count || 0;
      this.overviewBlockedCount.textContent = s.blocked_count || 0;
      this.overviewTrieNodes.textContent = s.trie_nodes || 0;

      // Render category bars
      if (s.category_stats && this.overviewCategoryBars) {
        const catMap = {
          politics: { name: "涉政违规", color: "#ef4444" },
          violence: { name: "暴恐血腥", color: "#f97316" },
          pornography: { name: "色情低俗", color: "#ec4899" },
          gambling: { name: "赌博诈骗", color: "#eab308" },
          abuse: { name: "辱骂诽谤", color: "#a855f7" },
          advertisement: { name: "违规广告", color: "#0ea5e9" },
          contraband: { name: "违禁品", color: "#10b981" }
        };

        const total = s.total_words || 1;
        this.overviewCategoryBars.innerHTML = s.category_stats.map(cs => {
          const info = catMap[cs.id] || { name: cs.name || cs.id, color: "#818cf8" };
          const pct = Math.round((cs.count / total) * 100);

          // Update count badge in lexicon view
          const numEl = document.getElementById(`catNum${cs.id.charAt(0).toUpperCase() + cs.id.slice(1)}`);
          if (numEl) numEl.textContent = cs.count;
          if (cs.id === "pornography") {
            const p = document.getElementById("catNumPorn");
            if (p) p.textContent = cs.count;
          }
          if (cs.id === "advertisement") {
            const a = document.getElementById("catNumAd");
            if (a) a.textContent = cs.count;
          }

          return `
            <div class="cat-bar-item">
              <span class="cat-bar-lbl">${info.name}</span>
              <div class="cat-bar-track">
                <div class="cat-bar-fill" style="width: ${pct}%; background: ${info.color};"></div>
              </div>
              <span class="cat-bar-count">${cs.count}</span>
            </div>
          `;
        }).join("");

        const allNumEl = document.getElementById("catNumAll");
        if (allNumEl) allNumEl.textContent = s.total_words || 0;
      }
    } catch (e) {
      if (showErrorToast) console.warn("fetchStats error:", e);
    }
  }

  // ---------------- 2. Rooms Management ----------------
  async fetchRooms(showErrorToast = true) {
    try {
      const res = await this.apiFetch("/api/admin/rooms");
      const data = await res.json();
      const rooms = data.rooms || [];
      const summary = data.summary || {};

      this.statOnlineUsersVal.textContent = summary.online_user_count || 0;
      this.statRoomsVal.textContent = rooms.length;
      this.sideBadgeRooms.textContent = rooms.length;
      this.roomsCountHeaderBadge.textContent = `${rooms.length} 活跃房间`;

      this.renderRoomsTable(rooms);
    } catch (e) {
      if (showErrorToast) console.warn("fetchRooms error:", e);
    }
  }

  renderRoomsTable(rooms) {
    if (!this.adminRoomsTableBody) return;

    if (rooms.length === 0) {
      this.adminRoomsTableBody.innerHTML = `
        <tr>
          <td colspan="7" class="text-center text-muted py-4">当前大厅暂无活跃对局房间</td>
        </tr>
      `;
      return;
    }

    this.adminRoomsTableBody.innerHTML = rooms.map(r => {
      const allMembers = (r.players || []).concat(r.spectators || []);
      const memberChips = allMembers.map(m => `
        <span class="word-chip" style="font-size:0.75rem; padding: 2px 7px;">
          <span>${this.escapeHtml(m)}</span>
          <span class="word-chip-del" title="踢出该成员" onclick="window.adminApp.kickUser('${r.room_id}', '${m}')">&times;</span>
        </span>
      `).join(" ");

      const timeStr = r.created_at ? new Date(r.created_at * 1000).toLocaleTimeString() : "-";

      return `
        <tr>
          <td><code class="text-cyan font-bold">${r.room_id}</code></td>
          <td><strong>${this.escapeHtml(r.name)}</strong></td>
          <td><span class="badge badge-sm badge-outline">${this.escapeHtml(r.owner || '无')}</span></td>
          <td>
            <div style="margin-bottom: 4px;">
              <span class="text-xs text-muted">${(r.players || []).length} 选手 / ${(r.spectators || []).length} 观战</span>
            </div>
            <div>${memberChips}</div>
          </td>
          <td><span class="badge ${r.game_state === 'idle' ? 'badge-sm' : 'badge-success'}">${r.game_state || 'idle'}</span></td>
          <td class="text-xs text-muted">${timeStr}</td>
          <td>
            <button class="btn btn-xs btn-outline-danger" onclick="window.adminApp.disbandRoom('${r.room_id}')">
              🚪 强制解散
            </button>
          </td>
        </tr>
      `;
    }).join("");
  }

  async disbandRoom(roomId) {
    if (!confirm(`确认强制解散房间 [${roomId}]？房间内所有用户将被请退回大厅。`)) return;
    try {
      const res = await this.apiFetch("/api/admin/rooms/disband", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ room_id: roomId, reason: "管理控制台强制解散" })
      });
      const data = await res.json();
      this.showToast(data.message || `房间 ${roomId} 已解散`, "success");
      this.fetchRooms();
    } catch (e) {
      this.showToast(`解散失败: ${e.message}`, "error");
    }
  }

  async kickUser(roomId, username) {
    if (!confirm(`确认将选手 [${username}] 强制移出房间 [${roomId}]？`)) return;
    try {
      const res = await this.apiFetch("/api/admin/rooms/kick", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ room_id: roomId, username: username, reason: "管理员请离房间" })
      });
      const data = await res.json();
      this.showToast(data.message || `已将 ${username} 移出房间`, "success");
      this.fetchRooms();
    } catch (e) {
      this.showToast(`移出失败: ${e.message}`, "error");
    }
  }

  // ---------------- 3. Broadcast ----------------
  async sendBroadcast() {
    const text = this.quickBroadcastText.value.trim();
    const radio = document.querySelector('input[name="quickBroadcastChannel"]:checked');
    const channel = radio ? radio.value : "all";

    if (!text) {
      this.showToast("广播通告内容不能为空", "warning");
      return;
    }

    try {
      const res = await this.apiFetch("/api/admin/broadcast", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ content: text, channel: channel })
      });
      const data = await res.json();
      this.showToast(data.message || "广播已成功下发！", "success");
      this.quickBroadcastText.value = "";
    } catch (e) {
      this.showToast(`广播下发失败: ${e.message}`, "error");
    }
  }

  // ---------------- 4. Mute Management ----------------
  async fetchMutedUsers() {
    try {
      const res = await this.apiFetch("/api/admin/users/muted");
      const data = await res.json();
      const list = data.muted_users || [];
      this.renderMutedList(list);
    } catch (e) {
      console.warn("fetchMutedUsers error:", e);
    }
  }

  renderMutedList(list) {
    if (!this.mutedUsersContainer) return;
    this.mutedCountBadge.textContent = `${list.length} 人`;
    this.sideBadgeMuted.textContent = list.length;

    if (list.length === 0) {
      this.mutedUsersContainer.innerHTML = `<span class="text-muted text-xs">暂无被禁言用户 (全服发言正常)</span>`;
      return;
    }

    this.mutedUsersContainer.innerHTML = list.map(u => `
      <span class="muted-chip">
        <span>🔇 <strong>${this.escapeHtml(u.username)}</strong></span>
        <span class="text-xs text-muted">(${Math.round(u.remaining_seconds)}s)</span>
        <span class="muted-chip-unmute" title="立即解禁" onclick="window.adminApp.executeUnmute('${u.username}')">&times;</span>
      </span>
    `).join("");
  }

  async executeMute() {
    const username = this.muteTargetUser.value.trim();
    const duration = parseInt(this.muteDurationSelect.value, 10);
    if (!username) {
      this.showToast("请输入要禁言的用户名", "warning");
      return;
    }

    try {
      const res = await this.apiFetch("/api/admin/users/mute", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username: username, duration: duration })
      });
      const data = await res.json();
      this.showToast(data.message || `用户 ${username} 禁言生效`, "success");
      this.muteTargetUser.value = "";
      this.fetchMutedUsers();
    } catch (e) {
      this.showToast(`禁言失败: ${e.message}`, "error");
    }
  }

  async executeUnmute(username = null) {
    const target = username || this.muteTargetUser.value.trim();
    if (!target) {
      this.showToast("请输入要解禁的用户名", "warning");
      return;
    }

    try {
      const res = await this.apiFetch("/api/admin/users/unmute", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username: target })
      });
      const data = await res.json();
      this.showToast(data.message || `用户 ${target} 已解禁`, "success");
      this.fetchMutedUsers();
    } catch (e) {
      this.showToast(`解禁失败: ${e.message}`, "error");
    }
  }

  // ---------------- 5. Censorship Policy & Sandbox ----------------
  async setPolicyMode(mode) {
    try {
      const res = await this.apiFetch("/api/admin/censor/mode", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ mode: mode })
      });
      const data = await res.json();
      this.showToast(data.message || `审查策略已切换为 ${mode.toUpperCase()}`, "success");
      this.fetchStats();
    } catch (e) {
      this.showToast(`策略切换失败: ${e.message}`, "error");
    }
  }

  async runSandbox() {
    const text = this.standaloneSandboxText.value.trim();
    if (!text) {
      this.showToast("请输入待诊断的文本", "warning");
      return;
    }

    try {
      const res = await this.apiFetch("/api/admin/censor/test", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: text })
      });
      const data = await res.json();
      const r = data.test_result || {};

      this.standaloneSandboxResult.style.display = "block";
      this.standaloneLatency.textContent = `${r.elapsed_ms || 0} ms`;
      this.standaloneFilteredText.textContent = r.filtered_text || text;

      if (r.hit_words && r.hit_words.length > 0) {
        this.standaloneHitWords.innerHTML = r.hit_words.map(w => `<span class="hit-tag">⚠️ ${this.escapeHtml(w)}</span>`).join(" ");
      } else {
        this.standaloneHitWords.innerHTML = `<span class="text-success text-xs font-bold">✓ 未发现违规或敏感词 (完全合规)</span>`;
      }

      if (r.hit_categories && r.hit_categories.length > 0) {
        this.standaloneHitCats.innerHTML = r.hit_categories.map(c => `<span class="hit-cat-tag">🏷️ ${this.escapeHtml(c)}</span>`).join(" ");
      } else {
        this.standaloneHitCats.innerHTML = `<span class="text-muted text-xs">无触发分类</span>`;
      }
    } catch (e) {
      this.showToast(`沙箱诊断失败: ${e.message}`, "error");
    }
  }

  // ---------------- 6. Lexicon & Batch Import ----------------
  async fetchLexicon() {
    try {
      const res = await this.apiFetch("/api/admin/censor/words");
      const data = await res.json();
      this.allLexiconWords = data.words || [];
      this.filterAndRenderLexicon();
    } catch (e) {
      console.warn("fetchLexicon error:", e);
    }
  }

  filterAndRenderLexicon() {
    if (!this.lexiconChipsContainerStandalone) return;
    const query = (this.lexiconSearchInput.value || "").trim().toLowerCase();
    const cat = this.currentLexiconCat;

    let filtered = this.allLexiconWords;
    if (cat !== "all") {
      filtered = filtered.filter(w => w.category === cat);
    }
    if (query) {
      filtered = filtered.filter(w => w.word.toLowerCase().includes(query));
    }

    if (filtered.length === 0) {
      this.lexiconChipsContainerStandalone.innerHTML = `
        <div class="text-center text-muted py-4 w-100">
          未检索到匹配的敏感词条 (可点击右上角「批量导入」添加)
        </div>
      `;
      return;
    }

    const catNameMap = {
      politics: "涉政",
      violence: "暴恐",
      pornography: "色情",
      gambling: "赌博",
      abuse: "辱骂",
      advertisement: "广告",
      contraband: "违禁品"
    };

    this.lexiconChipsContainerStandalone.innerHTML = filtered.map(w => `
      <span class="word-chip">
        <span class="word-chip-cat cat-tag-${w.category}">${catNameMap[w.category] || w.category}</span>
        <span>${this.escapeHtml(w.word)}</span>
        <span class="word-chip-del" title="删除该词条" onclick="window.adminApp.deleteWord('${w.word}')">&times;</span>
      </span>
    `).join("");
  }

  async addNewWord() {
    const word = this.newWordTextInput.value.trim();
    const category = this.newWordCatSelect.value;
    if (!word) {
      this.showToast("请输入新增词条内容", "warning");
      return;
    }

    try {
      const res = await this.apiFetch("/api/admin/censor/words", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ word: word, category: category })
      });
      const data = await res.json();
      this.showToast(data.message || `词条 [${word}] 添加成功`, "success");
      this.newWordTextInput.value = "";
      this.fetchLexicon();
      this.fetchStats();
    } catch (e) {
      this.showToast(`添加词条失败: ${e.message}`, "error");
    }
  }

  async deleteWord(word) {
    if (!confirm(`确认从敏感词库中删除词条 [${word}]？`)) return;
    try {
      const res = await this.apiFetch("/api/admin/censor/words", {
        method: "DELETE",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ word: word })
      });
      const data = await res.json();
      this.showToast(data.message || `词条 [${word}] 已移除`, "info");
      this.fetchLexicon();
      this.fetchStats();
    } catch (e) {
      this.showToast(`删除失败: ${e.message}`, "error");
    }
  }

  // ---------------- Batch Import Modal Handlers ----------------
  openImportModal() {
    this.selectedFileToImport = null;
    this.dropZoneText.textContent = "点击或拖拽 TXT / JSON 词库文件至此上传";
    this.importTextarea.value = "";
    this.modalBatchImport.style.display = "flex";
    this.modalBatchImport.classList.add("open");
  }

  closeImportModal() {
    this.modalBatchImport.style.display = "none";
    this.modalBatchImport.classList.remove("open");
  }

  handleSelectedFile(file) {
    this.selectedFileToImport = file;
    this.dropZoneText.innerHTML = `已选择文件: <strong>${this.escapeHtml(file.name)}</strong> (${(file.size / 1024).toFixed(1)} KB)`;
  }

  async submitBatchImport() {
    const defaultCat = this.importDefaultCategory.value;

    // Case 1: Uploading a file
    if (this.selectedFileToImport) {
      const formData = new FormData();
      formData.append("file", this.selectedFileToImport);
      formData.append("category", defaultCat);

      try {
        this.showToast(`正在上传并解析文件 [${this.selectedFileToImport.name}]...`, "info");
        const res = await this.apiFetch("/api/admin/censor/words/upload", {
          method: "POST",
          body: formData
        });
        const data = await res.json();
        this.showToast(data.message || "批量导入成功！", "success");
        this.closeImportModal();
        this.fetchLexicon();
        this.fetchStats();
      } catch (e) {
        this.showToast(`批量导入失败: ${e.message}`, "error");
      }
      return;
    }

    // Case 2: Direct textarea text
    const textContent = this.importTextarea.value.trim();
    if (!textContent) {
      this.showToast("请上传词库文件或在文本框中粘贴词条", "warning");
      return;
    }

    try {
      this.showToast("正在批量录入词库...", "info");
      const res = await this.apiFetch("/api/admin/censor/words/import", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ words_input: textContent, category: defaultCat })
      });
      const data = await res.json();
      this.showToast(data.message || "批量录入完成！", "success");
      this.closeImportModal();
      this.fetchLexicon();
      this.fetchStats();
    } catch (e) {
      this.showToast(`录入失败: ${e.message}`, "error");
    }
  }

  // ---------------- 7. Audit Stream ----------------
  async fetchAuditLogs(showErrorToast = true) {
    try {
      const res = await this.apiFetch("/api/admin/censor/logs?limit=50");
      const data = await res.json();
      const logs = data.logs || [];
      this.renderAuditTable(logs);
    } catch (e) {
      if (showErrorToast) console.warn("fetchAuditLogs error:", e);
    }
  }

  renderAuditTable(logs) {
    if (!this.auditLogsTableBody) return;
    this.auditStreamCountBadge.textContent = `${logs.length} 条记录`;

    if (logs.length === 0) {
      this.auditLogsTableBody.innerHTML = `
        <tr>
          <td colspan="8" class="text-center text-muted py-4">当前系统未产生违规拦截记录 (运行良好)</td>
        </tr>
      `;
      return;
    }

    const actionBadgeMap = {
      mask: '<span class="badge badge-warning badge-sm">🟡 掩码脱敏</span>',
      block: '<span class="badge badge-danger badge-sm">🔴 阻断拦截</span>',
      audit: '<span class="badge badge-outline badge-sm">🔵 仅审计放行</span>'
    };

    this.auditLogsTableBody.innerHTML = logs.map(l => `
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

  // ---------------- 7. Authentication & Token Security ----------------
  showAuthModal(msg = "") {
    if (this.adminAuthModal) {
      this.adminAuthModal.style.display = "flex";
      this.adminAuthModal.classList.add("open");
    }
    if (this.authAlertBanner) {
      if (msg) {
        this.authAlertBanner.textContent = msg;
        this.authAlertBanner.style.display = "block";
      } else {
        this.authAlertBanner.style.display = "none";
      }
    }
    if (this.authPasswordInput) {
      this.authPasswordInput.value = "";
      setTimeout(() => this.authPasswordInput.focus(), 100);
    }
  }

  hideAuthModal() {
    if (this.adminAuthModal) {
      this.adminAuthModal.style.display = "none";
      this.adminAuthModal.classList.remove("open");
    }
    if (this.authAlertBanner) this.authAlertBanner.style.display = "none";
  }

  async verifyAuth() {
    try {
      const res = await this.apiFetch("/api/admin/verify");
      if (res.ok) {
        this.refreshAllData();
        this.startAutoPoll();
      } else {
        this.showAuthModal("安全会话未通过校验，请重新登录");
      }
    } catch (e) {
      this.showAuthModal("安全会话已过期，请重新输入管理员密码");
    }
  }

  async handleAuthLogin() {
    const pwd = this.authPasswordInput ? this.authPasswordInput.value.trim() : "";
    if (!pwd) {
      this.showAuthModal("请输入管理员密码");
      return;
    }
    try {
      const res = await fetch("/api/admin/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ password: pwd })
      });
      if (res.ok) {
        const data = await res.json();
        this.adminToken = data.token;
        sessionStorage.setItem("arenax_admin_token", data.token);
        this.hideAuthModal();
        this.showToast("管理员身份鉴权成功，已解锁全量管控面板", "success");
        this.refreshAllData();
        this.startAutoPoll();
      } else {
        const err = await res.json();
        this.showAuthModal(err.detail || "密码错误，请重新输入");
      }
    } catch (e) {
      this.showAuthModal("连接服务端鉴权失败: " + e.message);
    }
  }

  async handleAuthLogout() {
    const prevToken = this.adminToken;
    this.adminToken = "";
    sessionStorage.removeItem("arenax_admin_token");
    localStorage.removeItem("arenax_admin_token");

    // 终止定时后台轮询
    if (this.autoPollInterval) {
      clearInterval(this.autoPollInterval);
      this.autoPollInterval = null;
    }

    // 调用服务端注销接口作废当前 Token
    if (prevToken) {
      try {
        await fetch("/api/admin/logout", {
          method: "POST",
          headers: {
            "Authorization": `Bearer ${prevToken}`,
            "X-Admin-Token": prevToken
          }
        });
      } catch (e) {
        // ignore
      }
    }

    this.showAuthModal("您已安全退出管理员登录状态，如需操作请重新认证");
    this.showToast("已注销管理员凭据并安全退出", "info");
  }

  // ---------------- 8. Question Bank Manager ----------------
  async fetchQuestions() {
    try {
      const res = await this.apiFetch("/api/admin/questions");
      const data = await res.json();
      const list = data.questions || [];
      if (this.sideBadgeQuestions) this.sideBadgeQuestions.textContent = list.length;
      if (!this.questionsTableBody) return;
      if (list.length === 0) {
        this.questionsTableBody.innerHTML = `<tr><td colspan="6" class="text-center text-muted py-4">题库暂无题目，可点击上方按钮录入</td></tr>`;
        return;
      }
      this.questionsTableBody.innerHTML = list.map(q => `
        <tr>
          <td><span class="badge badge-accent">#${q.id}</span></td>
          <td><span class="badge badge-sm">${this.escapeHtml(q.category || "综合")}</span></td>
          <td class="font-bold">${this.escapeHtml(q.question)}</td>
          <td>
            <div class="flex flex-col gap-1 text-xs text-muted">
              ${(q.options || []).map(opt => `<span>${this.escapeHtml(opt)}</span>`).join("")}
            </div>
          </td>
          <td><span class="badge badge-success font-bold">${this.escapeHtml(q.answer)}</span></td>
          <td>
            <button class="btn btn-xs btn-outline btn-danger btn-delete-question" data-id="${q.id}">删除</button>
          </td>
        </tr>
      `).join("");
      this.questionsTableBody.querySelectorAll(".btn-delete-question").forEach(btn => {
        btn.addEventListener("click", () => this.executeDeleteQuestion(btn.dataset.id));
      });
    } catch (e) {
      console.error("fetchQuestions error:", e);
    }
  }

  async executeAddQuestion() {
    const qText = document.getElementById("newQText")?.value.trim();
    const qCat = document.getElementById("newQCategory")?.value.trim() || "计算机网络";
    const optA = document.getElementById("newQOptionA")?.value.trim();
    const optB = document.getElementById("newQOptionB")?.value.trim();
    const optC = document.getElementById("newQOptionC")?.value.trim();
    const optD = document.getElementById("newQOptionD")?.value.trim();
    const ans = document.getElementById("newQAnswer")?.value.trim().toUpperCase() || "A";

    const opts = [optA, optB, optC, optD].filter(Boolean);
    if (!qText || opts.length < 2) {
      this.showToast("请输入题目描述且至少填写 2 个选项", "warning");
      return;
    }

    try {
      const res = await this.apiFetch("/api/admin/questions", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question: qText, options: opts, answer: ans, category: qCat })
      });
      const data = await res.json();
      if (data.success) {
        this.showToast(`考题已成功发布至题库 (ID: ${data.question?.id})`, "success");
        if (this.modalAddQuestion) this.modalAddQuestion.style.display = "none";
        document.getElementById("newQText").value = "";
        this.fetchQuestions();
      } else {
        this.showToast(data.error || "添加考题失败", "danger");
      }
    } catch (e) {
      this.showToast("添加考题异常: " + e.message, "danger");
    }
  }

  async executeDeleteQuestion(qid) {
    if (!confirm(`确定要彻底删除题目 #${qid} 吗？`)) return;
    try {
      const res = await this.apiFetch(`/api/admin/questions/${qid}`, { method: "DELETE" });
      const data = await res.json();
      if (data.success) {
        this.showToast(`题目 #${qid} 已从题库删除`, "info");
        this.fetchQuestions();
      } else {
        this.showToast(data.error || "删除失败", "danger");
      }
    } catch (e) {
      this.showToast("删除题目异常: " + e.message, "danger");
    }
  }

  async executeImportQuestions() {
    const raw = document.getElementById("importQuestionsTextarea")?.value.trim();
    if (!raw) {
      this.showToast("请粘贴题目 JSON 数组", "warning");
      return;
    }
    let parsed;
    try {
      parsed = JSON.parse(raw);
    } catch (e) {
      this.showToast("JSON 语法解析错误，请检查格式", "danger");
      return;
    }
    try {
      const res = await this.apiFetch("/api/admin/questions/import", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ questions_input: parsed })
      });
      const data = await res.json();
      if (data.success) {
        this.showToast(data.message || `成功导入 ${data.imported_count} 道考题`, "success");
        if (this.modalImportQuestions) this.modalImportQuestions.style.display = "none";
        this.fetchQuestions();
      } else {
        this.showToast(data.error || "批量导入失败", "danger");
      }
    } catch (e) {
      this.showToast("导入题目异常: " + e.message, "danger");
    }
  }

  // ---------------- 9. IP Firewall ----------------
  async fetchFirewallIps() {
    try {
      const res = await this.apiFetch("/api/admin/firewall/ips");
      const data = await res.json();
      const ips = data.banned_ips || [];
      if (this.sideBadgeBannedIps) this.sideBadgeBannedIps.textContent = ips.length;
      if (!this.firewallTableBody) return;
      if (ips.length === 0) {
        this.firewallTableBody.innerHTML = `<tr><td colspan="3" class="text-center text-muted py-4">当前防火墙未封禁任何 IP</td></tr>`;
        return;
      }
      this.firewallTableBody.innerHTML = ips.map(ip => `
        <tr>
          <td><code class="font-mono" style="color: #ef4444; font-weight: bold;">${this.escapeHtml(ip)}</code></td>
          <td><span class="badge badge-danger">⛔ 传输层拒绝握手</span></td>
          <td>
            <button class="btn btn-xs btn-outline btn-unban-ip" data-ip="${this.escapeHtml(ip)}">解封 IP</button>
          </td>
        </tr>
      `).join("");
      this.firewallTableBody.querySelectorAll(".btn-unban-ip").forEach(btn => {
        btn.addEventListener("click", () => this.executeUnbanIp(btn.dataset.ip));
      });
    } catch (e) {
      console.error("fetchFirewallIps error:", e);
    }
  }

  async executeBanIp() {
    const ip = document.getElementById("banIpInput")?.value.trim();
    if (!ip) {
      this.showToast("请输入待封禁的 IP 地址", "warning");
      return;
    }
    try {
      const res = await this.apiFetch("/api/admin/firewall/ban", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ip })
      });
      const data = await res.json();
      if (data.success) {
        this.showToast(data.message || `IP [${ip}] 已成功封禁`, "success");
        if (document.getElementById("banIpInput")) document.getElementById("banIpInput").value = "";
        this.fetchFirewallIps();
      } else {
        this.showToast(data.error || "封禁失败", "danger");
      }
    } catch (e) {
      this.showToast("封禁 IP 异常: " + e.message, "danger");
    }
  }

  async executeUnbanIp(ip) {
    try {
      const res = await this.apiFetch("/api/admin/firewall/unban", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ip })
      });
      const data = await res.json();
      if (data.success) {
        this.showToast(data.message || `IP [${ip}] 已解除封禁`, "info");
        this.fetchFirewallIps();
      } else {
        this.showToast(data.error || "解除失败", "danger");
      }
    } catch (e) {
      this.showToast("解除封禁异常: " + e.message, "danger");
    }
  }

  // ---------------- 10. Rate Limiting ----------------
  async fetchRateLimit() {
    try {
      const res = await this.apiFetch("/api/admin/ratelimit");
      const data = await res.json();
      const rl = data.rate_limit || {};
      const chk = document.getElementById("rlEnabled");
      const burst = document.getElementById("rlBurst");
      const rate = document.getElementById("rlRate");
      if (chk) chk.checked = rl.enabled !== false;
      if (burst && rl.burst !== undefined) burst.value = rl.burst;
      if (rate && rl.rate !== undefined) rate.value = rl.rate;
    } catch (e) {
      console.error("fetchRateLimit error:", e);
    }
  }

  async executeSaveRateLimit() {
    const chk = document.getElementById("rlEnabled");
    const burst = document.getElementById("rlBurst");
    const rate = document.getElementById("rlRate");
    const payload = {
      enabled: chk ? chk.checked : true,
      burst: burst ? parseFloat(burst.value) : 10,
      rate: rate ? parseFloat(rate.value) : 5
    };
    try {
      const res = await this.apiFetch("/api/admin/ratelimit", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });
      const data = await res.json();
      if (data.success) {
        this.showToast("令牌桶限流与防刷屏策略已成功更新！", "success");
      } else {
        this.showToast(data.error || "保存失败", "danger");
      }
    } catch (e) {
      this.showToast("保存限流策略异常: " + e.message, "danger");
    }
  }

  // ---------------- Utilities ----------------
  escapeHtml(str) {
    if (!str) return "";
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#039;");
  }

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

  // ---------------- Authentication & Security Gate ----------------
  showAuthModal(alertMsg = "") {
    if (this.adminAuthModal) this.adminAuthModal.style.display = "flex";
    const layout = document.getElementById("adminAppLayout");
    if (layout) layout.style.setProperty("display", "none", "important");
    if (this.authAlertBanner) {
      if (alertMsg) {
        this.authAlertBanner.textContent = alertMsg;
        this.authAlertBanner.style.display = "block";
      } else {
        this.authAlertBanner.style.display = "none";
      }
    }
    if (this.authPasswordInput) {
      this.authPasswordInput.value = "";
      setTimeout(() => this.authPasswordInput.focus(), 120);
    }
  }

  hideAuthModal() {
    if (this.adminAuthModal) this.adminAuthModal.style.display = "none";
    const layout = document.getElementById("adminAppLayout");
    if (layout) layout.style.setProperty("display", "flex", "important");
  }

  async verifyAuth() {
    try {
      const res = await this.apiFetch("/api/admin/verify");
      if (res.ok) {
        this.hideAuthModal();
        this.refreshAllData();
        this.startAutoPoll();
        this.showToast("管理员凭证验证通过，已进入安全控制台", "success");
      } else {
        this.adminToken = "";
        sessionStorage.removeItem("arenax_admin_token");
        localStorage.removeItem("arenax_admin_token");
        this.showAuthModal("凭据已失效或过期，请重新登录");
      }
    } catch (e) {
      this.adminToken = "";
      sessionStorage.removeItem("arenax_admin_token");
      localStorage.removeItem("arenax_admin_token");
      this.showAuthModal("安全会话未授权，请输入口令");
    }
  }

  async handleAuthLogin() {
    const pwd = this.authPasswordInput ? this.authPasswordInput.value.trim() : "";
    if (!pwd) {
      if (this.authAlertBanner) {
        this.authAlertBanner.textContent = "请输入管理员口令！";
        this.authAlertBanner.style.display = "block";
      }
      return;
    }
    if (this.btnAuthLogin) this.btnAuthLogin.disabled = true;
    try {
      const res = await fetch("/api/admin/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ password: pwd })
      });
      const data = await res.json();
      if (res.ok && data.token) {
        this.adminToken = data.token;
        sessionStorage.setItem("arenax_admin_token", data.token);
        localStorage.setItem("arenax_admin_token", data.token);
        this.hideAuthModal();
        this.refreshAllData();
        this.startAutoPoll();
        this.showToast("🎉 管理员身份验证成功！控制台已全量加载", "success");
      } else {
        if (this.authAlertBanner) {
          this.authAlertBanner.textContent = data.detail || "访问密码错误，授权失败！";
          this.authAlertBanner.style.display = "block";
        }
      }
    } catch (e) {
      if (this.authAlertBanner) {
        this.authAlertBanner.textContent = "登录网络异常: " + e.message;
        this.authAlertBanner.style.display = "block";
      }
    } finally {
      if (this.btnAuthLogin) this.btnAuthLogin.disabled = false;
    }
  }

  async handleAuthLogout() {
    try {
      await this.apiFetch("/api/admin/logout", { method: "POST" });
    } catch (e) {}
    this.adminToken = "";
    sessionStorage.removeItem("arenax_admin_token");
    localStorage.removeItem("arenax_admin_token");
    if (this.autoPollInterval) clearInterval(this.autoPollInterval);
    this.showAuthModal("已安全退出 ArenaX 管理控制台");
    this.showToast("管理员已安全退出", "info");
  }
}

// Initialize on DOM load
window.addEventListener("DOMContentLoaded", () => {
  window.adminApp = new StandaloneAdminApp();
});
