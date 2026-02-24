/**
 * PolicyBot — Embeddable Chat Widget
 *
 * Usage:
 *   <script
 *     src="https://your-server.com/static/widget/chat-widget.js"
 *     data-client-id="cl_YOUR_CLIENT_ID"
 *     data-position="bottom-right"
 *     data-theme="light">
 *   </script>
 *
 * Security:
 *   The client_id is a PUBLIC, non-secret identifier — safe to embed
 *   in frontend code.  On init, the server validates it + the embedding
 *   domain and returns a short-lived session token.  All subsequent
 *   chat requests use only that token via the X-Widget-Token header.
 *   The secret api_key is NEVER used by the widget.
 */
(function () {
  "use strict";

  // -----------------------------------------------------------------------
  // 1. Read configuration from the <script> tag attributes
  // -----------------------------------------------------------------------
  const scriptTag = document.currentScript;
  const CLIENT_ID = scriptTag?.getAttribute("data-client-id") || "";
  const POSITION = scriptTag?.getAttribute("data-position") || "bottom-right";
  const THEME = scriptTag?.getAttribute("data-theme") || "light";

  // Derive the backend base URL from the script src
  const SCRIPT_SRC = scriptTag?.src || "";
  const BASE_URL = SCRIPT_SRC
    ? SCRIPT_SRC.replace(/\/static\/widget\/chat-widget\.js.*$/, "")
    : "";

  const INIT_URL = `${BASE_URL}/widget/init/`;
  const CHAT_URL = `${BASE_URL}/widget/chat/`;

  if (!CLIENT_ID) {
    console.error("[PolicyBot] Missing data-client-id attribute on the script tag.");
    return;
  }

  // -----------------------------------------------------------------------
  // 2. Session management
  // -----------------------------------------------------------------------
  const SESSION_KEY = "policybot_session_id";

  function getSessionId() {
    let sid = sessionStorage.getItem(SESSION_KEY);
    if (!sid) {
      sid = "wb_" + Date.now() + "_" + Math.random().toString(36).substring(2, 11);
      sessionStorage.setItem(SESSION_KEY, sid);
    }
    return sid;
  }

  // -----------------------------------------------------------------------
  // 3. Styles (injected into shadow DOM to avoid conflicts)
  // -----------------------------------------------------------------------
  function getStyles(cfg) {
    const primary = cfg.primary_color || "#c0392b";
    const gradStart = (cfg.header_gradient && cfg.header_gradient[0]) || primary;
    const gradEnd = (cfg.header_gradient && cfg.header_gradient[1]) || primary;

    const positionCSS = POSITION === "bottom-left"
      ? "left: 20px; right: auto;"
      : "right: 20px; left: auto;";

    const fabPositionCSS = POSITION === "bottom-left"
      ? "left: 20px; right: auto;"
      : "right: 20px; left: auto;";

    return `
      :host { all: initial; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; }

      *, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }

      /* ---------- FAB ---------- */
      .pb-fab {
        position: fixed; bottom: 20px; ${fabPositionCSS}
        width: 56px; height: 56px; border-radius: 50%;
        background: linear-gradient(135deg, ${gradStart}, ${gradEnd});
        color: #fff; border: none; cursor: pointer;
        box-shadow: 0 4px 12px rgba(0,0,0,.25);
        z-index: 2147483647; display: flex; align-items: center; justify-content: center;
        transition: transform .2s ease, box-shadow .2s ease;
      }
      .pb-fab:hover { transform: scale(1.08); box-shadow: 0 6px 20px rgba(0,0,0,.3); }
      .pb-fab svg { width: 26px; height: 26px; fill: currentColor; }
      .pb-fab.pb-hidden { display: none; }

      /* ---------- Chat panel ---------- */
      .pb-panel {
        position: fixed; bottom: 90px; ${positionCSS}
        width: 380px; max-width: calc(100vw - 32px);
        height: 560px; max-height: calc(100vh - 120px);
        background: #fff; border-radius: 16px;
        box-shadow: 0 8px 30px rgba(0,0,0,.18);
        z-index: 2147483647; display: flex; flex-direction: column;
        overflow: hidden; opacity: 0; transform: translateY(20px) scale(.96);
        transition: opacity .25s ease, transform .25s ease;
        pointer-events: none;
      }
      .pb-panel.pb-open { opacity: 1; transform: translateY(0) scale(1); pointer-events: auto; }

      /* ---------- Header ---------- */
      .pb-header {
        background: linear-gradient(135deg, ${gradStart}, ${gradEnd});
        color: #fff; padding: 16px 18px; display: flex; align-items: center; justify-content: space-between;
        flex-shrink: 0;
      }
      .pb-header-title { font-size: 16px; font-weight: 700; }
      .pb-header-actions { display: flex; gap: 10px; align-items: center; }
      .pb-header-btn {
        background: none; border: none; color: #fff; cursor: pointer; opacity: .85;
        font-size: 18px; line-height: 1; padding: 2px;
      }
      .pb-header-btn:hover { opacity: 1; }

      /* ---------- Messages ---------- */
      .pb-messages {
        flex: 1; overflow-y: auto; padding: 14px 14px 6px;
        background: #f7f8fa; display: flex; flex-direction: column; gap: 10px;
      }

      .pb-msg { display: flex; gap: 8px; max-width: 88%; animation: pb-fadeIn .25s ease; }
      .pb-msg.pb-user { align-self: flex-end; flex-direction: row-reverse; }
      .pb-msg.pb-bot  { align-self: flex-start; }

      .pb-avatar {
        width: 30px; height: 30px; border-radius: 50%; flex-shrink: 0;
        display: flex; align-items: center; justify-content: center;
        font-size: 12px; font-weight: 700; color: #fff;
        background: linear-gradient(135deg, ${gradStart}, ${gradEnd});
      }

      .pb-bubble {
        padding: 10px 14px; border-radius: 14px; font-size: 14px; line-height: 1.5;
        word-wrap: break-word; overflow-wrap: break-word;
      }
      .pb-bot .pb-bubble {
        background: #fff; color: #333; border-bottom-left-radius: 4px;
        box-shadow: 0 1px 4px rgba(0,0,0,.08);
      }
      .pb-user .pb-bubble {
        background: linear-gradient(135deg, ${gradStart}, ${gradEnd});
        color: #fff; border-bottom-right-radius: 4px;
      }

      .pb-bubble p { margin: 0 0 6px; } .pb-bubble p:last-child { margin-bottom: 0; }
      .pb-bubble ol, .pb-bubble ul { margin: 4px 0 4px 18px; }
      .pb-bubble li { margin-bottom: 3px; }
      .pb-bubble strong { font-weight: 600; }

      .pb-meta { font-size: 11px; color: #999; margin-top: 2px; padding: 0 38px; }
      .pb-meta.pb-meta-user { text-align: right; }

      .pb-sources {
        font-size: 11px; color: #777; background: #f0f0f0;
        padding: 6px 10px; border-radius: 8px; margin-top: 4px;
      }

      /* ---------- Quick actions ---------- */
      .pb-quick-actions { display: flex; flex-wrap: wrap; gap: 6px; padding: 6px 14px 10px; background: #f7f8fa; }
      .pb-quick-btn {
        padding: 6px 14px; border-radius: 18px; border: 1.5px solid #ddd;
        background: #fff; color: #333; font-size: 13px; cursor: pointer;
        transition: border-color .2s, background .2s;
      }
      .pb-quick-btn:hover { border-color: ${primary}; background: ${primary}11; }

      /* ---------- Typing indicator ---------- */
      .pb-typing { display: none; align-self: flex-start; gap: 8px; }
      .pb-typing.pb-show { display: flex; }
      .pb-typing-dots { display: flex; gap: 4px; padding: 10px 14px; background: #fff; border-radius: 14px; box-shadow: 0 1px 4px rgba(0,0,0,.08); }
      .pb-typing-dots span { width: 6px; height: 6px; border-radius: 50%; background: ${primary}; animation: pb-bounce 1.4s infinite; }
      .pb-typing-dots span:nth-child(2) { animation-delay: .2s; }
      .pb-typing-dots span:nth-child(3) { animation-delay: .4s; }

      /* ---------- Input bar ---------- */
      .pb-input-bar {
        display: flex; gap: 8px; padding: 12px 14px; background: #fff;
        border-top: 1px solid #eee; flex-shrink: 0;
      }
      .pb-input {
        flex: 1; padding: 10px 14px; border: 1.5px solid #e0e0e0; border-radius: 24px;
        font-size: 14px; outline: none; font-family: inherit;
        transition: border-color .2s;
      }
      .pb-input:focus { border-color: ${primary}; }
      .pb-input::placeholder { color: #aaa; }
      .pb-send {
        width: 40px; height: 40px; border-radius: 50%; border: none;
        background: linear-gradient(135deg, ${gradStart}, ${gradEnd});
        color: #fff; cursor: pointer; display: flex; align-items: center; justify-content: center;
        flex-shrink: 0; transition: opacity .2s;
      }
      .pb-send:disabled { opacity: .5; cursor: not-allowed; }
      .pb-send svg { width: 18px; height: 18px; fill: currentColor; }

      /* ---------- Branding ---------- */
      .pb-branding {
        text-align: center; font-size: 11px; color: #bbb; padding: 4px 0 8px;
        background: #fff; flex-shrink: 0;
      }

      /* ---------- Error ---------- */
      .pb-error {
        background: #fef2f2; color: #b91c1c; padding: 8px 12px;
        border-radius: 8px; font-size: 12px; border-left: 3px solid #b91c1c;
        margin: 0 14px 8px;
      }

      /* ---------- Animations ---------- */
      @keyframes pb-fadeIn { from { opacity: 0; transform: translateY(6px); } to { opacity: 1; transform: translateY(0); } }
      @keyframes pb-bounce { 0%,60%,100% { transform: translateY(0); } 30% { transform: translateY(-8px); } }

      /* ---------- Mobile ---------- */
      @media (max-width: 480px) {
        .pb-panel { width: 100vw; height: 100vh; max-height: 100vh; bottom: 0; left: 0; right: 0; border-radius: 0; }
        .pb-fab { bottom: 16px; }
      }
    `;
  }

  // -----------------------------------------------------------------------
  // 4. Simple markdown renderer
  // -----------------------------------------------------------------------
  function renderMarkdown(text) {
    let html = text
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;");

    // Bold
    html = html.replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");

    const lines = html.split("\n");
    const result = [];
    let inList = false;
    let listType = "";

    for (const line of lines) {
      const numMatch = line.match(/^(\d+)\.\s+(.+)/);
      const bulletMatch = line.match(/^[-•*]\s+(.+)/);

      if (numMatch) {
        if (!inList || listType !== "ol") { if (inList) result.push(`</${listType}>`); result.push("<ol>"); inList = true; listType = "ol"; }
        result.push(`<li>${numMatch[2]}</li>`);
      } else if (bulletMatch) {
        if (!inList || listType !== "ul") { if (inList) result.push(`</${listType}>`); result.push("<ul>"); inList = true; listType = "ul"; }
        result.push(`<li>${bulletMatch[1]}</li>`);
      } else {
        if (inList) { result.push(`</${listType}>`); inList = false; listType = ""; }
        if (line.trim()) result.push(`<p>${line}</p>`);
      }
    }
    if (inList) result.push(`</${listType}>`);
    return result.join("");
  }

  // -----------------------------------------------------------------------
  // 5. Time helper
  // -----------------------------------------------------------------------
  function timeAgo() {
    return "just now";
  }

  // -----------------------------------------------------------------------
  // 6. SVG icons
  // -----------------------------------------------------------------------
  const ICON_CHAT = `<svg viewBox="0 0 24 24"><path d="M20 2H4c-1.1 0-2 .9-2 2v18l4-4h14c1.1 0 2-.9 2-2V4c0-1.1-.9-2-2-2z"/></svg>`;
  const ICON_CLOSE = `✕`;
  const ICON_SEND = `<svg viewBox="0 0 24 24"><path d="M2.01 21L23 12 2.01 3 2 10l15 2-15 2z"/></svg>`;

  // -----------------------------------------------------------------------
  // 7. Widget class
  // -----------------------------------------------------------------------
  class PolicyBotWidget {
    constructor() {
      this.config = null;
      this.token = null;         // session token from /widget/init/
      this.isOpen = false;
      this.isLoading = false;
      this.sessionId = getSessionId();
      this._init();
    }

    async _init() {
      try {
        // The client_id is a public identifier — safe to send.
        // The server returns a short-lived session token for all further calls.
        const res = await fetch(INIT_URL, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ client_id: CLIENT_ID }),
        });
        const data = await res.json();
        if (!res.ok) {
          console.error("[PolicyBot]", data.error || "Initialization failed");
          return;
        }
        this.config = data.config;
        this.token = data.token;
        this._render();
      } catch (err) {
        console.error("[PolicyBot] Failed to initialize widget:", err);
      }
    }

    _render() {
      // Create shadow host
      this.host = document.createElement("div");
      this.host.id = "policybot-widget";
      document.body.appendChild(this.host);

      const shadow = this.host.attachShadow({ mode: "open" });

      // Inject styles
      const style = document.createElement("style");
      style.textContent = getStyles(this.config);
      shadow.appendChild(style);

      // FAB button
      this.fab = document.createElement("button");
      this.fab.className = "pb-fab";
      this.fab.innerHTML = ICON_CHAT;
      this.fab.setAttribute("aria-label", "Open chat");
      this.fab.addEventListener("click", () => this._toggle());
      shadow.appendChild(this.fab);

      // Chat panel
      this.panel = document.createElement("div");
      this.panel.className = "pb-panel";
      this.panel.innerHTML = this._panelHTML();
      shadow.appendChild(this.panel);

      // Cache DOM refs
      this.messagesEl = shadow.querySelector(".pb-messages");
      this.inputEl = shadow.querySelector(".pb-input");
      this.sendBtn = shadow.querySelector(".pb-send");
      this.typingEl = shadow.querySelector(".pb-typing");
      this.quickActionsEl = shadow.querySelector(".pb-quick-actions");

      // Events
      shadow.querySelector(".pb-close-btn").addEventListener("click", () => this._toggle());
      this.sendBtn.addEventListener("click", () => this._send());
      this.inputEl.addEventListener("keydown", (e) => {
        if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); this._send(); }
      });

      // Quick action clicks
      shadow.querySelectorAll(".pb-quick-btn").forEach((btn) => {
        btn.addEventListener("click", () => {
          this.inputEl.value = btn.textContent;
          this._send();
        });
      });

      // Add welcome message
      this._addMessage(this.config.welcome_message, "bot");
    }

    _panelHTML() {
      const cfg = this.config;
      const orgName = cfg.organization_name || "Assistant";
      const quickActions = cfg.quick_actions || [];

      let quickHTML = "";
      if (quickActions.length) {
        quickHTML = quickActions
          .map((a) => `<button class="pb-quick-btn">${this._esc(typeof a === "string" ? a : a.label)}</button>`)
          .join("");
      }

      return `
        <div class="pb-header">
          <span class="pb-header-title">${this._esc(orgName)} Assistant</span>
          <div class="pb-header-actions">
            <button class="pb-header-btn pb-close-btn" aria-label="Close">${ICON_CLOSE}</button>
          </div>
        </div>
        <div class="pb-messages"></div>
        <div class="pb-typing pb-msg pb-bot">
          <div class="pb-avatar">${this._esc(orgName.charAt(0))}</div>
          <div class="pb-typing-dots"><span></span><span></span><span></span></div>
        </div>
        ${quickHTML ? `<div class="pb-quick-actions">${quickHTML}</div>` : ""}
        <div class="pb-input-bar">
          <input class="pb-input" type="text" placeholder="${this._esc(cfg.placeholder || "Type your message…")}" maxlength="2000">
          <button class="pb-send" aria-label="Send">${ICON_SEND}</button>
        </div>
        <div class="pb-branding">${this._esc(cfg.branding_text || "")}</div>
      `;
    }

    _toggle() {
      this.isOpen = !this.isOpen;
      this.panel.classList.toggle("pb-open", this.isOpen);
      this.fab.classList.toggle("pb-hidden", this.isOpen);
      if (this.isOpen) {
        this.inputEl.focus();
        this._scrollBottom();
      }
    }

    _addMessage(text, type, sources) {
      const cfg = this.config;
      const wrapper = document.createElement("div");

      // Message row
      const msgDiv = document.createElement("div");
      msgDiv.className = `pb-msg pb-${type}`;

      if (type === "bot") {
        const avatar = document.createElement("div");
        avatar.className = "pb-avatar";
        avatar.textContent = (cfg.organization_name || "B").charAt(0);
        msgDiv.appendChild(avatar);
      }

      const bubble = document.createElement("div");
      bubble.className = "pb-bubble";
      if (type === "bot") {
        bubble.innerHTML = renderMarkdown(text);
      } else {
        bubble.textContent = text;
      }
      msgDiv.appendChild(bubble);
      wrapper.appendChild(msgDiv);

      // Meta line
      const meta = document.createElement("div");
      meta.className = `pb-meta ${type === "user" ? "pb-meta-user" : ""}`;
      meta.textContent = type === "bot"
        ? `${cfg.organization_name || "AI"} Assistant · ${timeAgo()}`
        : timeAgo();
      wrapper.appendChild(meta);

      // Sources
      if (sources && sources.length) {
        const titles = [...new Set(sources.map((s) => s.document_title).filter(Boolean))];
        if (titles.length) {
          const srcDiv = document.createElement("div");
          srcDiv.className = "pb-sources";
          srcDiv.textContent = `Source${titles.length > 1 ? "s" : ""}: ${titles.join(", ")}`;
          wrapper.appendChild(srcDiv);
        }
      }

      this.messagesEl.appendChild(wrapper);
      this._scrollBottom();
    }

    _showTyping() { this.typingEl.classList.add("pb-show"); this._scrollBottom(); }
    _hideTyping() { this.typingEl.classList.remove("pb-show"); }

    _showError(msg) {
      const el = document.createElement("div");
      el.className = "pb-error";
      el.textContent = msg;
      this.messagesEl.appendChild(el);
      this._scrollBottom();
      setTimeout(() => el.remove(), 5000);
    }

    _scrollBottom() {
      requestAnimationFrame(() => {
        this.messagesEl.scrollTop = this.messagesEl.scrollHeight;
      });
    }

    _setLoading(v) {
      this.isLoading = v;
      this.sendBtn.disabled = v;
      this.inputEl.disabled = v;
      if (v) this._showTyping(); else this._hideTyping();
    }

    async _send() {
      const text = (this.inputEl.value || "").trim();
      if (!text || this.isLoading) return;

      this._addMessage(text, "user");
      this.inputEl.value = "";
      this._setLoading(true);

      // Hide quick actions after first user message
      if (this.quickActionsEl) {
        this.quickActionsEl.style.display = "none";
      }

      try {
        // Chat requests use the session token — the API key is NOT sent.
        const res = await fetch(CHAT_URL, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-Widget-Token": this.token,
          },
          body: JSON.stringify({
            message: text,
            session_id: this.sessionId,
            include_sources: true,
          }),
        });
        const data = await res.json();

        // If token expired, try re-initializing once
        if (res.status === 403 && data.error && data.error.includes("expired")) {
          await this._reinit();
          return this._retrySend(text);
        }

        if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);

        // Update session_id if server assigned one
        if (data.session_id) {
          this.sessionId = data.session_id;
          sessionStorage.setItem(SESSION_KEY, this.sessionId);
        }

        this._addMessage(data.message || "No response received.", "bot", data.sources);
      } catch (err) {
        this._showError(`Failed: ${err.message}`);
        console.error("[PolicyBot]", err);
      } finally {
        this._setLoading(false);
        this.inputEl.focus();
      }
    }

    /** Re-initialise to get a fresh token (e.g. after expiry). */
    async _reinit() {
      try {
        const res = await fetch(INIT_URL, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ client_id: CLIENT_ID }),
        });
        const data = await res.json();
        if (res.ok && data.token) {
          this.token = data.token;
        }
      } catch (_) { /* best-effort */ }
    }

    /** Retry a single send after re-init. */
    async _retrySend(text) {
      try {
        const res = await fetch(CHAT_URL, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-Widget-Token": this.token,
          },
          body: JSON.stringify({
            message: text,
            session_id: this.sessionId,
            include_sources: true,
          }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
        if (data.session_id) {
          this.sessionId = data.session_id;
          sessionStorage.setItem(SESSION_KEY, this.sessionId);
        }
        this._addMessage(data.message || "No response received.", "bot", data.sources);
      } catch (err) {
        this._showError(`Failed: ${err.message}`);
      }
    }

    _esc(str) {
      const d = document.createElement("div");
      d.textContent = str;
      return d.innerHTML;
    }
  }

  // -----------------------------------------------------------------------
  // 8. Auto-start
  // -----------------------------------------------------------------------
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", () => new PolicyBotWidget());
  } else {
    new PolicyBotWidget();
  }
})();






