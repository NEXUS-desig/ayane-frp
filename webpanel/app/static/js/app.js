/* 绫音FRP 控制台 — 前端应用逻辑（配合 templates/app.html）。
   所有接口契约与后端 app/api/*.py 一致；只做展示与交互，不改任何请求格式。 */
'use strict';

// ===== appState: 全局状态与行为 =====
const appState = {
  currentSection: 'dashboard',
  currentAdminTab: 'admin-frps',
  sidebarCollapsed: false,
  confirmCallback: null,
  formCallback: null,
  formFields: [],
  _dialogStack: [],
  _formBusy: false,
  _confirmBusy: false,
  tunnelToDelete: null,
  tunnelToConfig: null,
  adminUsersData: [],
  _certs: [],
  _certEditId: null,
  trafficRange: 24,
  userEmail: '',

  // ===== 初始化 =====
  init() {
    this.checkAdmin();
    // 节点状态无感自动刷新：只刷新当前可见页面；后台标签页暂停，回到页面立即补刷
    const refreshNodeViews = (force) => {
      if (!force && document.hidden) return;
      const activeSection = id => {
        const el = document.getElementById(id);
        return !!(el && el.classList.contains('active'));
      };
      const activeTab = id => {
        const el = document.getElementById(id);
        return !!(el && el.classList.contains('active'));
      };
      if (activeSection('section-dashboard')) this.refreshNodeStats();
      if (activeSection('section-nodes')) this.loadNodes();
      if (activeSection('section-tunnels')) this.loadTunnels();
      if (activeTab('tab-admin-nodes')) this.loadAdminNodes();
      if (activeTab('tab-admin-traffic-flags')) this.loadTrafficFlags();
      if (activeTab('tab-admin-frps')) {
        this.loadAdminFRPS();
        this.loadTraffic(true);
      }
    };
    this._refreshNodeViews = refreshNodeViews;
    setInterval(() => refreshNodeViews(false), 10000);
    document.addEventListener('visibilitychange', () => {
      if (!document.hidden) refreshNodeViews(true);
    });
    this.loadMembershipLevelsMap();
    this.updateGreeting();
    this.loadAds();
    const adSlot = document.getElementById('adSlot');
    if (adSlot) {
      adSlot.addEventListener('mouseenter', () => this._stopAdRotate());
      adSlot.addEventListener('mouseleave', () => this._startAdRotate());
    }
    this.loadDashboard();
    this.loadTunnels();
    this.loadNodes();
    this.loadPointsShop();
    this.loadProfile();
    // 首屏即应用头像与背景，避免要进个人中心才生效
    this.api('GET', '/api/user-info').then(d => {
      this.applyAvatar(d.avatar_url || '');
      this.applyBackground(d.background_url || '');
    }).catch(() => {});
    // 侧边栏折叠状态记忆在 localStorage（仅桌面端）
    if (localStorage.getItem('cf-sb') === '1' && window.innerWidth > 768) {
      this.sidebarCollapsed = true;
      document.getElementById('sidebar').classList.add('collapsed');
    }
    this.syncSidebarToggle();
    this.wireChrome();
  },

  // 弹层焦点管理、Escape、响应式抽屉与管理后台 tab 的键盘操作
  wireChrome() {
    document.querySelectorAll('.tab-content').forEach(panel => {
      const id = panel.id.replace(/^tab-/, 'tabbtn-');
      if (document.getElementById(id)) panel.setAttribute('aria-labelledby', id);
    });
    const tabs = Array.from(document.querySelectorAll('#adminTabs [role="tab"]'));
    tabs.forEach(tab => {
      tab.addEventListener('keydown', (e) => {
        const i = tabs.indexOf(tab);
        let next = null;
        if (e.key === 'ArrowRight') next = tabs[(i + 1) % tabs.length];
        else if (e.key === 'ArrowLeft') next = tabs[(i - 1 + tabs.length) % tabs.length];
        else if (e.key === 'Home') next = tabs[0];
        else if (e.key === 'End') next = tabs[tabs.length - 1];
        if (!next) return;
        e.preventDefault();
        next.focus();
        next.click();
      });
    });
    document.querySelectorAll('.modal-overlay').forEach(overlay => {
      overlay.addEventListener('click', (e) => {
        if (e.target !== overlay) return;
        const id = overlay.id;
        if ((id === 'formModal' && this._formBusy) || (id === 'confirmModal' && this._confirmBusy)) return;
        if (id === 'confirmModal') this.closeConfirm();
        else if (id === 'pickerModal') this.closePicker();
        else if (id === 'formModal') this.closeForm();
        else if (id === 'otpModal') this.closeOtp();
        else if (id === 'checkinModal') this.closeCheckin();
        else if (id === 'configModal') this.closeConfig();
      });
    });
    const formModal = document.getElementById('formModal');
    if (formModal) {
      formModal.addEventListener('keydown', (e) => {
        if (e.key !== 'Enter' || e.isComposing) return;
        const tag = (e.target.tagName || '').toLowerCase();
        if (tag === 'textarea' || tag === 'button' || tag === 'a') return;
        if (this._formBusy) return;
        e.preventDefault();
        this.formSubmit();
      });
    }
    document.addEventListener('keydown', (e) => {
      const sidebar = document.getElementById('sidebar');
      const sidebarOpen = sidebar.classList.contains('mobile-open');
      if (e.key === 'Escape') {
        const top = this._dialogStack[this._dialogStack.length - 1];
        if (top) {
          if ((top === 'formModal' && this._formBusy) || (top === 'confirmModal' && this._confirmBusy)) return;
          e.preventDefault();
          if (top === 'confirmModal') this.closeConfirm();
          else if (top === 'pickerModal') this.closePicker();
          else if (top === 'formModal') this.closeForm();
          else if (top === 'otpModal') this.closeOtp();
          else if (top === 'checkinModal') this.closeCheckin();
          else if (top === 'configModal') this.closeConfig();
          return;
        }
        if (sidebarOpen) { e.preventDefault(); this.closeMobileSidebar(true); }
        return;
      }
      if (e.key === 'Tab') {
        const top = this._dialogStack[this._dialogStack.length - 1];
        if (top) { this._trapFocus(e, document.getElementById(top)); return; }
        if (sidebarOpen && window.innerWidth <= 768) this._trapFocus(e, sidebar);
      }
    });
    let chartResizeTimer = 0;
    window.addEventListener('resize', () => {
      const sidebar = document.getElementById('sidebar');
      if (window.innerWidth > 768 && sidebar.classList.contains('mobile-open')) this.closeMobileSidebar(false);
      clearTimeout(chartResizeTimer);
      chartResizeTimer = setTimeout(() => {
        const dash = document.getElementById('section-dashboard');
        const admin = document.getElementById('section-admin');
        if (dash && dash.classList.contains('active')) this.loadUserTraffic();
        if (admin && admin.classList.contains('active')) this.loadTraffic();
      }, 220);
    });
  },

  openOverlay(id, focusSelector) {
    const overlay = document.getElementById(id);
    if (!overlay) return;
    const active = document.activeElement;
    if (!overlay.classList.contains('open')) {
      overlay._returnFocus = active && active !== document.body ? active : null;
      overlay.classList.add('open');
      this._dialogStack.push(id);
    }
    this._syncAppInert();
    const target = focusSelector ? overlay.querySelector(focusSelector) : null;
    const first = target || overlay.querySelector('[data-autofocus]') || this._focusables(overlay)[0];
    requestAnimationFrame(() => { if (first && document.contains(first)) first.focus(); });
  },

  closeOverlay(id, restoreFocus) {
    const overlay = document.getElementById(id);
    if (!overlay || !overlay.classList.contains('open')) return;
    overlay.classList.remove('open');
    this._dialogStack = this._dialogStack.filter(x => x !== id);
    this._syncAppInert();
    const ret = overlay._returnFocus;
    overlay._returnFocus = null;
    const owner = ret && ret.closest ? ret.closest('.modal-overlay') : null;
    if (restoreFocus !== false && ret && document.contains(ret) && (!owner || owner.classList.contains('open'))) {
      requestAnimationFrame(() => { try { ret.focus(); } catch (e) {} });
    } else if (restoreFocus !== false && window.innerWidth <= 768) {
      const btn = document.getElementById('mobileMenuBtn');
      if (btn) requestAnimationFrame(() => btn.focus());
    }
  },

  _syncAppInert() {
    const app = document.querySelector('.app');
    if (app) app.inert = this._dialogStack.length > 0;
  },

  _focusables(scope) {
    if (!scope) return [];
    const sel = 'a[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';
    return Array.from(scope.querySelectorAll(sel)).filter(el => el.getClientRects().length > 0 && !el.closest('[hidden]'));
  },

  _trapFocus(e, scope) {
    const items = this._focusables(scope);
    if (!items.length) { e.preventDefault(); return; }
    const first = items[0], last = items[items.length - 1];
    const active = document.activeElement;
    if (e.shiftKey && (active === first || !scope.contains(active))) {
      e.preventDefault(); last.focus();
    } else if (!e.shiftKey && (active === last || !scope.contains(active))) {
      e.preventDefault(); first.focus();
    }
  },

  updateGreeting() {
    const el = document.getElementById('dashGreetingTime');
    if (!el) return;
    const h = new Date().getHours();
    el.textContent = h < 6 ? '夜深了' : h < 11 ? '早上好' : h < 14 ? '中午好' : h < 18 ? '下午好' : '晚上好';
  },

  // ===== 管理员识别 =====
  checkAdmin() {
    fetch('/api/user-info')
      .then(r => r.json())
      .then(data => {
        this.userEmail = data.email || '';
        if (data.role === 'admin' || data.username === 'admin') {
          document.getElementById('adminMenuGroup').style.display = '';
          // 仅管理员加载后台数据（避免普通用户触发 403 提示）
          this.loadAdminUsers();
          this.loadAdminNodes();
          this.loadAdminCodes();
          this.loadAdminFRPS();
          this.loadAdminMembershipLevels();
          this.loadTraffic();
        }
      })
      .catch(() => {});
  },

  // ===== 侧边栏 =====
  toggleSidebar() {
    this.sidebarCollapsed = !this.sidebarCollapsed;
    document.getElementById('sidebar').classList.toggle('collapsed', this.sidebarCollapsed);
    localStorage.setItem('cf-sb', this.sidebarCollapsed ? '1' : '0');
    this.syncSidebarToggle();
  },

  syncSidebarToggle() {
    const btn = document.getElementById('sidebarToggleBtn');
    if (!btn) return;
    const label = this.sidebarCollapsed ? '展开侧边栏' : '折叠侧边栏';
    btn.setAttribute('aria-label', label);
    btn.setAttribute('title', label);
    btn.setAttribute('aria-expanded', this.sidebarCollapsed ? 'false' : 'true');
  },

  openMobileSidebar() {
    const sidebar = document.getElementById('sidebar');
    const overlay = document.getElementById('sidebarOverlay');
    const btn = document.getElementById('mobileMenuBtn');
    const active = document.activeElement;
    this._sidebarReturnFocus = active && active !== document.body && active !== document.documentElement ? active : null;
    sidebar.classList.add('mobile-open');
    overlay.classList.add('open');
    overlay.setAttribute('aria-hidden', 'false');
    if (btn) btn.setAttribute('aria-expanded', 'true');
    const main = document.getElementById('mainContent');
    if (main && window.innerWidth <= 768) main.inert = true;
    const current = sidebar.querySelector('.menu-item.active') || sidebar.querySelector('.sb-close');
    requestAnimationFrame(() => { if (current) current.focus(); });
  },

  closeMobileSidebar(restoreFocus) {
    const sidebar = document.getElementById('sidebar');
    const wasOpen = sidebar.classList.contains('mobile-open');
    sidebar.classList.remove('mobile-open');
    const overlay = document.getElementById('sidebarOverlay');
    overlay.classList.remove('open');
    overlay.setAttribute('aria-hidden', 'true');
    const btn = document.getElementById('mobileMenuBtn');
    if (btn) btn.setAttribute('aria-expanded', 'false');
    const main = document.getElementById('mainContent');
    if (main) main.inert = false;
    if (wasOpen && restoreFocus) {
      const back = this._sidebarReturnFocus || btn;
      if (back && document.contains(back)) requestAnimationFrame(() => back.focus());
    }
    this._sidebarReturnFocus = null;
  },

  toggleMobileSidebar() {
    const sidebar = document.getElementById('sidebar');
    if (sidebar.classList.contains('mobile-open')) this.closeMobileSidebar(true);
    else this.openMobileSidebar();
  },

  closeMobileSidebarIfNeeded() {
    if (window.innerWidth <= 768) this.closeMobileSidebar(false);
  },

  // ===== 分区切换 =====
  switchSection(id) {
    const wasMobileNav = window.innerWidth <= 768 && document.getElementById('sidebar').classList.contains('mobile-open');
    if (id === 'tunnels' || id === 'dashboard') this.loadTrafficSummary();
    if (id === 'dashboard') this.loadUserTraffic();
    document.querySelectorAll('.section').forEach(s => s.classList.remove('active'));
    const target = document.getElementById('section-' + id);
    if (target) target.classList.add('active');
    document.querySelectorAll('.menu-item').forEach(m => {
      m.classList.remove('active');
      m.removeAttribute('aria-current');
    });
    const menuItem = document.querySelector('.menu-item[data-section="' + id + '"]');
    if (menuItem) {
      menuItem.classList.add('active');
      menuItem.setAttribute('aria-current', 'page');
    }
    const titles = { dashboard: '控制台', tunnels: '隧道列表', nodes: '节点', points: '积分商城', server: '兑换服务器', profile: '个人中心', admin: '管理员后台' };
    const barTitle = document.getElementById('mobileBarTitle');
    if (barTitle) barTitle.textContent = titles[id] || '绫音FRP';
    document.title = (titles[id] ? titles[id] + ' · ' : '') + '绫音FRP';
    this.currentSection = id;
    this.closeMobileSidebarIfNeeded();
    const main = document.getElementById('mainContent');
    if (main) main.scrollTop = 0;
    if (wasMobileNav && target) {
      const h1 = target.querySelector('h1');
      if (h1) { h1.setAttribute('tabindex', '-1'); h1.focus({ preventScroll: true }); }
    }
    switch (id) {
      case 'dashboard': this.loadDashboard(); this.loadAds(); break;
      case 'tunnels': this.loadTunnels(); break;
      case 'nodes': this.loadNodes(); break;
      case 'points': this.loadPointsShop(); break;
      case 'server': this.loadServerPlan(); break;
      case 'profile': this.loadProfile(); break;
      case 'admin':
        this.loadAdminUsers(); this.loadAdminNodes(); this.loadAdminCodes();
        this.loadAdminFRPS(); this.loadAdminMembershipLevels(); this.loadTraffic();
        this.loadAdminCertificate(); this.loadAdminCerts(); break;
    }
  },

  logout() { window.location.href = '/logout'; },

  // ===== 基础组件 =====
  showToast(msg, type, duration) {
    type = type || 'info';
    duration = duration || (type === 'error' ? 5200 : 3400);
    const container = document.getElementById('toastContainer');
    const icons = {
      success: '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="m3.5 8.4 2.8 2.8 6.2-6.4" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>',
      error: '<svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="6.2" fill="none" stroke="currentColor" stroke-width="1.6"/><path d="M8 4.8v4M8 11.1v.1" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>',
      warning: '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 1.8 15 14H1L8 1.8z" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"/><path d="M8 6.2v3.2M8 11.6v.1" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/></svg>',
      info: '<svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="6.2" fill="none" stroke="currentColor" stroke-width="1.6"/><path d="M8 7.2v3.6M8 4.9v.1" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>'
    };
    // 最多保持 3 条，避免连续报错铺满屏幕
    while (container.children.length >= 3) container.firstElementChild.remove();
    const toast = document.createElement('div');
    toast.className = 'toast toast-' + type;
    toast.setAttribute('role', type === 'error' ? 'alert' : 'status');
    toast.innerHTML = '<span class="toast-icon">' + (icons[type] || icons.info) + '</span>' +
      '<span class="toast-msg">' + this.escapeHtml(msg) + '</span>' +
      '<button class="toast-close" type="button" aria-label="关闭通知">&times;</button>';
    container.appendChild(toast);
    let timer = 0;
    const dismiss = () => {
      if (!toast.isConnected) return;
      clearTimeout(timer);
      toast.classList.add('toast-out');
      timer = setTimeout(() => toast.remove(), 220);
    };
    const schedule = () => { clearTimeout(timer); timer = setTimeout(dismiss, duration); };
    toast.querySelector('.toast-close').addEventListener('click', dismiss);
    toast.addEventListener('mouseenter', () => clearTimeout(timer));
    toast.addEventListener('mouseleave', schedule);
    schedule();
  },

  fmtNum(n) {
    if (n === null || n === undefined || n === '') return '-';
    const v = Number(n);
    return Number.isFinite(v) ? v.toLocaleString('zh-CN') : String(n);
  },

  fmtBytes(n) {
    const v = Number(n);
    if (!Number.isFinite(v)) return '-';
    if (v >= 1073741824) return (v / 1073741824).toFixed(2) + ' GB';
    if (v >= 1048576) return (v / 1048576).toFixed(1) + ' MB';
    if (v >= 1024) return (v / 1024).toFixed(1) + ' KB';
    return Math.round(v) + ' B';
  },
  fmtAgo(seconds) {
    if (seconds === null || seconds === undefined || seconds === '') return '-';
    const sec = Number(seconds);
    if (!Number.isFinite(sec) || sec < 0) return '-';
    if (sec < 60) return '刚刚';
    if (sec < 3600) return Math.floor(sec / 60) + ' 分钟前';
    if (sec < 86400) return Math.floor(sec / 3600) + ' 小时前';
    if (sec < 2592000) return Math.floor(sec / 86400) + ' 天前';
    return '超过 30 天';
  },

  memberLabel(v) {
    if (v === null || v === undefined || v === '' || v === 'free' || v === 0 || v === '0') return '免费';
    const key = String(v);
    if (this.membershipLevels[key]) return this.membershipLevels[key];
    return String(v);
  },

  // 会员等级名称表（数据库里 membership_level 可能存 id，也可能存名字）
  membershipLevels: {},
  setMembershipLevels(list) {
    (list || []).forEach(l => {
      const name = (l.level_name === 'free') ? '免费' : (l.level_name || ('等级 ' + l.id));
      this.membershipLevels[String(l.id)] = name;
    });
    if (this._myLevelRaw !== undefined) {
      const a = document.getElementById('statMembership');
      if (a) a.textContent = this.memberLabel(this._myLevelRaw);
      const b = document.getElementById('pointsMyMember');
      if (b) b.textContent = this.memberLabel(this._myLevelRaw);
      const c = document.getElementById('profileMembership');
      if (c) c.textContent = this.memberLabel(this._myLevelRaw);
      const d = document.getElementById('pointsExpire');
      if (d) d.textContent = this.memberLabel(this._myLevelRaw) === '免费'
        ? '长期' : (this._myExpiryRaw ? String(this._myExpiryRaw).slice(0, 10) : '永久');
    }
  },

  async loadMembershipLevelsMap() {
    if (this._levelsPromise) return this._levelsPromise;
    this._levelsPromise = (async () => {
      try {
        const data = await this.api('GET', '/api/membership/levels');
        this.setMembershipLevels(data.levels ?? data ?? []);
        if (this.currentSection === 'admin') this.loadAdminUsers();
      } catch (e) { /* 名称表加载失败时退回原值显示 */ }
      return this.membershipLevels;
    })();
    return this._levelsPromise;
  },

  escapeHtml(str) {
    const d = document.createElement('div');
    d.textContent = str === null || str === undefined ? '' : String(str);
    return d.innerHTML;
  },

  // ===== 确认弹窗 =====
  showConfirm(msg, callback, title, danger) {
    document.getElementById('confirmMessage').textContent = msg;
    document.getElementById('confirmTitle').textContent = title || '确认';
    const btn = document.getElementById('confirmBtn');
    btn.textContent = danger ? '确认删除' : '确认';
    btn.className = 'btn ' + (danger ? 'btn-danger' : 'btn-primary');
    btn.disabled = false;
    const cancel = document.getElementById('confirmCancelBtn');
    if (cancel) cancel.disabled = false;
    this.confirmCallback = callback;
    this._confirmBusy = false;
    this.openOverlay('confirmModal', danger ? '#confirmCancelBtn' : '#confirmBtn');
  },

  closeConfirm() {
    if (this._confirmBusy) return;
    this.closeOverlay('confirmModal');
    this.confirmCallback = null;
  },

  confirmAction() {
    if (this._confirmBusy) return;
    const cb = this.confirmCallback;
    if (typeof cb !== 'function') { this.closeConfirm(); return; }
    const btn = document.getElementById('confirmBtn');
    const cancel = document.getElementById('confirmCancelBtn');
    let result;
    try { result = cb(); } catch (e) { result = Promise.resolve(); }
    if (!result || typeof result.then !== 'function') {
      this.closeConfirm();
      return;
    }
    this._confirmBusy = true;
    const original = btn.textContent;
    btn.disabled = true;
    btn.textContent = '处理中…';
    if (cancel) cancel.disabled = true;
    result.catch(() => {}).finally(() => {
      this._confirmBusy = false;
      btn.disabled = false;
      btn.textContent = original;
      if (cancel) cancel.disabled = false;
      this.closeOverlay('confirmModal');
      this.confirmCallback = null;
    });
  },

  // ===== 卡片选择器 =====
  openPicker(field, hidden, trigger) {
    this._picker = { field, hidden, trigger, selected: hidden.value || '' };
    document.getElementById('pickerTitle').textContent = field.label || '请选择';
    const grid = document.getElementById('pickerGrid');
    const options = field.options || [];
    if (!options.length) {
      grid.innerHTML = '<p class="note">暂无可选项</p>';
    } else {
      grid.innerHTML = options.map(o => {
        const selected = String(o.value) === String(hidden.value);
        return '<button type="button" class="picker-card' + (selected ? ' selected' : '') +
          '" data-picker-value="' + this.escapeHtml(String(o.value)) + '" aria-pressed="' + (selected ? 'true' : 'false') + '">' +
          '<span class="picker-card__name">' + this.escapeHtml(o.label || '') + '</span>' +
          (o.desc ? '<span class="picker-card__desc">' + this.escapeHtml(o.desc) + '</span>' : '') +
          (o.meta ? '<span class="picker-card__meta">' + this.escapeHtml(o.meta) + '</span>' : '') +
          (o.badge ? '<span class="badge ' + (o.badgeClass || 'badge-muted') + '">' + this.escapeHtml(o.badge) + '</span>' : '') +
        '</button>';
      }).join('');
      grid.querySelectorAll('[data-picker-value]').forEach(btn => {
        btn.addEventListener('click', () => {
          this._picker.selected = btn.getAttribute('data-picker-value');
          grid.querySelectorAll('.picker-card').forEach(c => { c.classList.remove('selected'); c.setAttribute('aria-pressed', 'false'); });
          btn.classList.add('selected');
          btn.setAttribute('aria-pressed', 'true');
        });
      });
    }
    const pickerGrid = document.getElementById('pickerGrid');
    this.openOverlay('pickerModal', pickerGrid && pickerGrid.querySelector('.picker-card.selected:not([disabled])') ? '.picker-card.selected:not([disabled])' : '.picker-card:not([disabled])');
  },

  closePicker() {
    this.closeOverlay('pickerModal');
    this._picker = null;
  },

  confirmPicker() {
    const p = this._picker;
    if (!p) return;
    if (!p.selected) { this.showToast('请先选择一个选项', 'warning'); return; }
    p.hidden.value = p.selected;
    const opt = (p.field.options || []).find(o => String(o.value) === String(p.selected));
    if (opt) p.trigger.textContent = opt.label + (opt.badge ? ' · ' + opt.badge : '');
    p.hidden.dispatchEvent(new Event('change', { bubbles: true }));
    p.trigger.setAttribute('aria-invalid', 'false');
    const err = p.trigger.closest('.form-group') && p.trigger.closest('.form-group').querySelector('.form-error');
    if (err) err.remove();
    this.closePicker();
    requestAnimationFrame(() => { try { p.trigger.focus(); } catch (e) {} });
  },

  // ===== 表单弹窗（动态字段） =====
  _attachFieldSummary(f, group, input) {
    if (typeof f.summary !== 'function') return;
    const el = document.createElement('p');
    el.className = 'form-hint';
    el.id = 'formFieldSummary_' + f.name;
    group.appendChild(el);
    const update = () => {
      let text = '';
      try { text = f.summary(this._formFieldValue(f.name)) || ''; } catch (e) { text = ''; }
      el.textContent = text;
      el.style.display = text ? '' : 'none';
    };
    input.addEventListener('change', update);
    input.addEventListener('input', update);
    update();
  },

  _formFieldValue(name) {
    const el = document.getElementById('formField_' + name);
    return el ? String(el.value || '') : '';
  },

  _refreshDependentSelects() {
    (this.formFields || []).forEach(f => {
      if (!f.excludeFrom) return;
      const select = document.getElementById('formField_' + f.name);
      if (!select) return;
      const excluded = this._formFieldValue(f.excludeFrom);
      const current = String(select.value || '');
      const opts = (f.options || []).filter(o => String(o.value) !== excluded);
      select.innerHTML = '';
      opts.forEach(o => {
        const opt = document.createElement('option');
        opt.value = o.value;
        opt.textContent = o.label;
        if (o.disabled) opt.disabled = true;
        if (String(o.value) === current) opt.selected = true;
        select.appendChild(opt);
      });
      if (!opts.some(o => String(o.value) === current)) {
        select.value = opts.length ? String(opts[0].value) : '';
      }
    });
  },

  _applyFormConditions() {
    this._refreshDependentSelects();
    (this.formFields || []).forEach(f => {
      if (!f.showWhen) return;
      const group = document.querySelector('#formModalBody .form-group[data-field="' + f.name + '"]');
      if (!group) return;
      const depVal = this._formFieldValue(f.showWhen.field);
      const values = Array.isArray(f.showWhen.values)
        ? f.showWhen.values.map(String) : [String(f.showWhen.value)];
      group.style.display = values.includes(depVal) ? '' : 'none';
    });
  },

  showForm(title, fields, callback, opts) {
    opts = opts || {};
    document.getElementById('formModalTitle').textContent = title;
    this.formFields = fields;
    this.formCallback = callback;
    const body = document.getElementById('formModalBody');
    body.innerHTML = '';
    fields.forEach(f => {
      const group = document.createElement('div');
      group.className = 'form-group';
      group.setAttribute('data-field', f.name);
      const label = document.createElement('label');
      label.textContent = f.label || f.name;
      if (f.required) {
        const req = document.createElement('span');
        req.className = 'req';
        req.textContent = '必填';
        label.appendChild(req);
      }
      if (f.type === 'picker') {
        const hidden = document.createElement('input');
        hidden.type = 'hidden';
        hidden.id = 'formField_' + f.name;
        hidden.value = f.value || '';
        const trigger = document.createElement('button');
        trigger.type = 'button';
        trigger.id = 'formPicker_' + f.name;
        trigger.className = 'form-input picker-trigger';
        trigger.setAttribute('aria-haspopup', 'dialog');
        const current = (f.options || []).find(o => String(o.value) === String(hidden.value));
        trigger.textContent = current ? current.label : (f.placeholder || '点击选择');
        trigger.disabled = !(f.options && f.options.length);
        trigger.addEventListener('click', () => this.openPicker(f, hidden, trigger));
        label.htmlFor = trigger.id;
        group.appendChild(label);
        group.appendChild(trigger);
        group.appendChild(hidden);
        if (f.hint) {
          const hint = document.createElement('p');
          hint.className = 'form-hint';
          hint.id = 'formFieldHint_' + f.name;
          hint.textContent = f.hint;
          trigger.setAttribute('aria-describedby', hint.id);
          group.appendChild(hint);
        }
        this._attachFieldSummary(f, group, hidden);
        body.appendChild(group);
        return;
      }
      label.htmlFor = 'formField_' + f.name;
      group.appendChild(label);
      let input;
      if (f.type === 'select') {
        input = document.createElement('select');
        input.className = 'form-select';
        (f.options || []).forEach(o => {
          const opt = document.createElement('option');
          opt.value = o.value;
          opt.textContent = o.label;
          if (o.disabled) opt.disabled = true;
          if (o.selected) opt.selected = true;
          input.appendChild(opt);
        });
      } else if (f.type === 'textarea') {
        input = document.createElement('textarea');
        input.className = 'form-input';
        input.rows = f.rows || 3;
      } else {
        input = document.createElement('input');
        input.className = 'form-input';
        input.type = f.type || 'text';
        input.placeholder = f.placeholder || '';
      }
      input.id = 'formField_' + f.name;
      if (f.autocomplete) input.setAttribute('autocomplete', f.autocomplete);
      if (f.integer) { input.inputMode = 'numeric'; input.setAttribute('step', '1'); }
      if (f.min !== undefined) input.min = f.min;
      if (f.max !== undefined) input.max = f.max;
      if (f.type === 'select') {
        // 只有显式给了 value 且命中选项时才设置，避免 value='' 把选择清空
        if (f.value !== undefined && f.value !== null && f.value !== '') input.value = f.value;
      } else {
        input.value = f.value === null || f.value === undefined ? '' : f.value;
      }
      if (f.readonly) {
        input.readOnly = true;
        input.classList.add('is-plain');
      }
      if (f.required) input.required = true;
      group.appendChild(input);
      if (f.hint) {
        const hint = document.createElement('p');
        hint.className = 'form-hint';
        hint.id = 'formFieldHint_' + f.name;
        hint.textContent = f.hint;
        input.setAttribute('aria-describedby', hint.id);
        group.appendChild(hint);
      }
      this._attachFieldSummary(f, group, input);
      const clear = () => this.clearFieldError(f.name);
      input.addEventListener('input', clear);
      input.addEventListener('change', clear);
      body.appendChild(group);
    });
    body.querySelectorAll('input, select, textarea').forEach(el => {
      el.addEventListener('change', () => this._applyFormConditions());
      if (el.type !== 'hidden' && el.tagName !== 'SELECT') {
        el.addEventListener('input', () => this._applyFormConditions());
      }
    });
    this._applyFormConditions();
    const btn = document.getElementById('formModalBtn');
    btn.style.display = opts.submit === false ? 'none' : '';
    btn.disabled = false;
    btn.textContent = opts.submitLabel || '提交';
    this._formBusy = false;
    this.openOverlay('formModal', '.modal-body input:not([type="hidden"]):not(.is-plain), .modal-body select, .modal-body textarea, .modal-body .picker-trigger:not([disabled])');
  },

  closeForm() {
    if (this._formBusy) return;
    this.closeOverlay('formModal');
    this.formCallback = null;
    this.formFields = [];
  },

  clearFieldError(name) {
    const el = document.getElementById('formField_' + name);
    if (!el) return;
    el.classList.remove('is-invalid');
    if (el.getAttribute('aria-invalid') === 'true') el.setAttribute('aria-invalid', 'false');
    const trigger = document.getElementById('formPicker_' + name);
    if (trigger) {
      trigger.classList.remove('is-invalid');
      trigger.setAttribute('aria-invalid', 'false');
    }
    const group = (trigger || el).closest('.form-group');
    if (group) group.querySelectorAll('.form-error').forEach(e => e.remove());
  },

  markFieldError(name, message) {
    const el = document.getElementById('formField_' + name);
    if (!el) return;
    const trigger = document.getElementById('formPicker_' + name);
    const focusEl = trigger || el;
    el.classList.add('is-invalid');
    el.setAttribute('aria-invalid', 'true');
    if (trigger) {
      trigger.classList.add('is-invalid');
      trigger.setAttribute('aria-invalid', 'true');
    }
    const group = focusEl.closest('.form-group');
    if (group) {
      let hint = group.querySelector('.form-error');
      if (!hint) {
        hint = document.createElement('p');
        hint.className = 'form-error';
        hint.id = 'formFieldError_' + name;
        group.appendChild(hint);
      }
      focusEl.setAttribute('aria-describedby', hint.id);
      hint.textContent = message;
    }
    focusEl.focus();
  },

  clearFieldErrors() {
    document.querySelectorAll('#formModalBody .form-error').forEach(e => e.remove());
    document.querySelectorAll('#formModalBody .form-input').forEach(e => {
      e.classList.remove('is-invalid');
      if (e.getAttribute('aria-invalid') === 'true') e.setAttribute('aria-invalid', 'false');
    });
    document.querySelectorAll('#formModalBody .picker-trigger').forEach(e => {
      e.classList.remove('is-invalid');
      if (e.getAttribute('aria-invalid') === 'true') e.setAttribute('aria-invalid', 'false');
    });
  },

  formSubmit() {
    if (this._formBusy) return;
    const data = {};
    this.formFields.forEach(f => {
      const el = document.getElementById('formField_' + f.name);
      data[f.name] = el ? el.value : '';
    });
    this.clearFieldErrors();

    for (const f of this.formFields) {
      const group = document.querySelector('#formModalBody .form-group[data-field="' + f.name + '"]');
      if (group && group.style.display === 'none') continue;
      const v = data[f.name];
      const empty = !(v !== null && v !== undefined && String(v).trim());
      if (f.required && empty) {
        this.markFieldError(f.name, (f.type === 'picker' ? '请选择' : '请填写') + (f.label || f.name));
        return;
      }
      if (f.type === 'number' && !empty && !/^-?\d+(\.\d+)?$/.test(String(v).trim())) {
        this.markFieldError(f.name, '请填写数字');
        return;
      }
      if (f.integer && !empty && !/^-?\d+$/.test(String(v).trim())) {
        this.markFieldError(f.name, '请填写整数');
        return;
      }
      if (f.type === 'number' && !empty) {
        const num = Number(v);
        if (f.min !== undefined && num < f.min) { this.markFieldError(f.name, '不能小于 ' + f.min); return; }
        if (f.max !== undefined && num > f.max) { this.markFieldError(f.name, '不能大于 ' + f.max); return; }
      }
      if (f.type === 'email' && !empty && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(String(v).trim())) {
        this.markFieldError(f.name, '邮箱格式不正确');
        return;
      }
    }

    if (typeof this.formCallback !== 'function') { this.closeForm(); return; }

    let result;
    try {
      result = this.formCallback(data);
    } catch (e) {
      this.showToast('提交失败，请稍后重试', 'error');
      return;
    }
    if (result && typeof result.then === 'function') {
      const btn = document.getElementById('formModalBtn');
      this._formBusy = true;
      const formClose = document.getElementById('formCloseBtn');
      const formCancel = document.getElementById('formCancelBtn');
      if (formModal) formModal.setAttribute('aria-busy', 'true');
      if (btn) {
        btn.disabled = true;
        btn.setAttribute('aria-busy', 'true');
        btn.textContent = '提交中…';
      }
      if (formClose) formClose.disabled = true;
      if (formCancel) formCancel.disabled = true;
      result.then(ok => {
        if (ok !== false) {
          this._formBusy = false;
          this.closeForm();
        }
      }).catch(() => { /* 失败：保留表单。接口错误已由 api() 提示 */ })
        .finally(() => {
          this._formBusy = false;
          if (formModal) formModal.removeAttribute('aria-busy');
          if (btn) {
            btn.disabled = false;
            btn.removeAttribute('aria-busy');
            btn.textContent = '提交';
          }
          if (formClose) formClose.disabled = false;
          if (formCancel) formCancel.disabled = false;
        });
    } else {
      this.closeForm();
    }
  },

  // ===== 复制 =====
  copyText(text) {
    if (!text) return;
    if (navigator.clipboard) {
      navigator.clipboard.writeText(text).then(() => this.showCopyIndicator()).catch(() => this.fallbackCopy(text));
    } else {
      this.fallbackCopy(text);
    }
  },

  fallbackCopy(text) {
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.style.position = 'fixed';
    ta.style.opacity = '0';
    document.body.appendChild(ta);
    ta.select();
    try { document.execCommand('copy'); } catch (e) { /* 忽略 */ }
    ta.remove();
    this.showCopyIndicator();
  },

  showCopyIndicator() {
    const el = document.getElementById('copyIndicator');
    el.classList.add('show');
    clearTimeout(this._copyTimer);
    this._copyTimer = setTimeout(() => el.classList.remove('show'), 1500);
  },

  // ===== API 封装 =====
  manualRefresh(btn, fn) {
    // 手动刷新：按钮期间禁用并旋转图标，完成/失败后恢复
    if (btn && btn.disabled) return;
    if (btn) { btn.disabled = true; btn.classList.add('is-busy'); }
    const done = () => {
      if (btn) { btn.disabled = false; btn.classList.remove('is-busy'); }
    };
    try {
      const p = fn();
      if (p && typeof p.finally === 'function') p.finally(done);
      else done();
    } catch (e) {
      done();
    }
  },

  async api(method, url, body) {
    const opts = {
      method: method,
      headers: {
        'Content-Type': 'application/json',
        'X-Requested-With': 'XMLHttpRequest'
      }
    };
    if (body) opts.body = JSON.stringify(body);
    try {
      const res = await fetch(url, opts);
      const text = await res.text();
      let data = null;
      try { data = text ? JSON.parse(text) : {}; } catch (e) { data = null; }
      if (!res.ok) {
        // 500 等错误会返回 HTML 错误页而不是 JSON —— 给出可读提示
        const msg = (data && (data.error || data.message))
          || (res.status >= 500 ? '服务器内部错误，请稍后重试（该功能可能暂不可用）'
                                : '请求失败 (' + res.status + ')');
        throw new Error(msg);
      }
      if (data === null) throw new Error('服务器响应格式异常');
      // 后端部分接口以 HTTP 200 + success:false 表示业务失败（积分不足、密码错误等）
      if (data && data.success === false && (data.error || data.message)) {
        throw new Error(data.error || data.message);
      }
      return data;
    } catch (err) {
      if (!(err instanceof Error)) throw err;
      this.showToast(err.message, 'error');
      throw err;
    }
  },

  // 数字滚动（reduced-motion 下直接显示）
  animateStat(id, value) {
    const el = document.getElementById(id);
    if (!el) return;
    if (value === null || value === undefined || value === '' || isNaN(Number(value))) {
      el.textContent = (value === null || value === undefined || value === '') ? '-' : String(value);
      return;
    }
    const target = Number(value);
    if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      el.textContent = this.fmtNum(target);
      return;
    }
    if (Math.abs(target) > 5000) { el.textContent = this.fmtNum(target); return; }
    const from = 0, dur = 620, t0 = performance.now();
    const step = (now) => {
      const k = Math.min((now - t0) / dur, 1);
      const eased = 1 - Math.pow(1 - k, 4);
      el.textContent = this.fmtNum(Math.round(from + (target - from) * eased));
      if (k < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  },

  // ================================================================
  //  控制台
  // ================================================================
  async loadDashboard() {
    this.loadTrafficSummary();
    this.loadUserTraffic();
    try {
      const stats = await this.api('GET', '/api/user/stats');
      this.animateStat('statTunnels', stats.tunnel_count ?? stats.tunnels ?? stats.total);
      this.animateStat('statOnline', stats.online_count ?? stats.online);
    } catch (e) { /* 卡片保持 '-' */ }
    try {
      const pts = await this.api('GET', '/api/user/points');
      this.animateStat('statPoints', pts.points);
      this._myLevelRaw = pts.membership_level;
      document.getElementById('statMembership').textContent = this.memberLabel(pts.membership_level);
    } catch (e) { /* 忽略 */ }
    try {
      const nodeStats = await this.api('GET', '/api/nodes/stats');
      this.animateStat('statOnlineNodes', nodeStats.online_nodes ?? nodeStats.online);
      this.animateStat('statClients', nodeStats.total_clients ?? nodeStats.clients);
    } catch (e) { /* 忽略 */ }
    try {
      const ci = await this.api('GET', '/api/checkin/stats');
      this.renderCheckinCalendar(ci);
    } catch (e) { /* 忽略 */ }
  },

  renderCheckinCalendar(data) {
    const el = document.getElementById('checkinCalendar');
    if (!data) { el.innerHTML = '<span class="muted">暂无签到数据</span>'; return; }
    const items = [
      ['连续签到', (data.streak ?? 0) + ' 天'],
      ['本月签到', (data.month ?? 0) + ' 次'],
      ['累计签到', (data.total ?? 0) + ' 次'],
    ];
    el.innerHTML = items.map(it =>
      '<div class="mini-stat"><span class="mini-stat__k">' + it[0] + '</span><span class="mini-stat__v">' + this.fmtNum(it[1]) + '</span></div>'
    ).join('');
  },

  // ===== 每日签到 =====
  withCaptcha() {
    return new Promise((resolve) => {
      if (!window.CFCaptcha) {
        this.showToast('验证码组件未加载', 'error');
        resolve(null);
        return;
      }
      CFCaptcha.open({ onSuccess: (id) => resolve(id), onCancel: () => resolve(null) });
    });
  },

  showCheckin() {
    this.openOverlay('checkinModal', '#checkinDoBtn');
    const btn = document.getElementById('checkinDoBtn');
    const sub = document.getElementById('checkinModalSub');
    this.api('GET', '/api/checkin/stats').then(stats => {
      const streak = stats.streak ?? 0;
      if (sub) sub.textContent = '连续签到 ' + streak + ' 天 · 本月 ' + (stats.month ?? 0) + ' 次';
      // streak 从今天往前数：>=1 说明今天已签到
      if (btn && streak >= 1) {
        btn.disabled = true;
        btn.textContent = '今日已签到';
      } else if (btn) {
        btn.disabled = false;
        btn.textContent = '签到';
      }
    }).catch(() => {});
  },

  closeCheckin() {
    this.closeOverlay('checkinModal');
    // 下次打开恢复初始视图
    const body = document.getElementById('checkinModalBody');
    if (body && this._checkinTpl) body.innerHTML = this._checkinTpl;
    const btn = document.getElementById('checkinDoBtn');
    if (btn) { btn.disabled = false; btn.textContent = '签到'; }
  },

  async doCheckin() {
    const captchaId = await this.withCaptcha();
    if (!captchaId) return;
    const btn = document.getElementById('checkinDoBtn');
    btn.disabled = true;
    btn.textContent = '签到中...';
    try {
      const res = await this.api('POST', '/api/checkin', { captcha_id: captchaId });
      document.getElementById('checkinModalBody').innerHTML =
        '<div class="checkin-result">' +
          '<div class="points-gained">+' + this.fmtNum(res.points ?? res.reward ?? 0) + '</div>' +
          '<div class="points-label">积分已到账</div>' +
          (res.streak ? '<div class="streak-info">连续签到 ' + res.streak + ' 天</div>' : '') +
          '<button class="checkin-btn-large" onclick="appState.closeCheckin()">完成</button>' +
        '</div>';
      this.showToast('签到成功！获得 ' + (res.points ?? res.reward ?? 0) + ' 积分', 'success');
      this.loadDashboard();
      this.loadPointsShop();
    } catch (e) {
      btn.disabled = false;
      btn.textContent = '签到';
    }
  },

  // ================================================================
  //  隧道
  // ================================================================
  fmtBytes(v) {
    v = Number(v) || 0;
    const units = ['B', 'KB', 'MB', 'GB', 'TB'];
    let i = 0;
    while (v >= 1024 && i < units.length - 1) { v /= 1024; i++; }
    return (i === 0 ? Math.round(v) : v.toFixed(v >= 100 ? 0 : 1)) + ' ' + units[i];
  },

  async loadTrafficSummary() {
    try {
      const [s, ut] = await Promise.all([
        this.api('GET', '/api/nodes/stats'),
        this.api('GET', '/api/stats/user-traffic?hours=1').catch(() => ({})),
      ]);
      const up = this.fmtBytes(ut.today_up);
      const down = this.fmtBytes(ut.today_down);
      const clients = s.total_clients ?? 0;
      const nodes = s.online_nodes ?? 0;
      const set = (id, text) => { const el = document.getElementById(id); if (el) el.textContent = text; };
      set('sumUpload', up);
      set('sumDownload', down);
      set('sumClients', clients);
      set('sumNodes', nodes);
      set('tunnelTrafficSummary', '今日 ↑' + String(up).replace(/ /g, '\u00a0') + ' · ↓' + String(down).replace(/ /g, '\u00a0') + ' · 连接 ' + clients);
    } catch (e) { /* 统计失败不影响页面 */ }
  },

  async refreshNodeStats() {
    // 仪表盘上的节点在线数静默更新，不触发数字动画
    try {
      const st = await this.api('GET', '/api/nodes/stats');
      const set = (id, v) => {
        const el = document.getElementById(id);
        if (!el || v == null) return;
        const text = this.fmtNum(v);
        if (el.textContent !== text) el.textContent = text;
      };
      set('statOnlineNodes', st.online_nodes);
      set('statClients', st.total_clients ?? st.clients);
      set('sumNodes', st.online_nodes);
    } catch (e) { /* 静默 */ }
  },

  // ===== 广告位（控制台横幅） =====
  async loadAds() {
    try {
      const d = await this.api('GET', '/api/ads');
      this._ads = (d.ads || []).filter(a => a && a.image_url);
    } catch (e) {
      this._ads = [];
    }
    const slot = document.getElementById('adSlot');
    if (!slot) return;
    if (!this._ads.length) {
      slot.hidden = true;
      this._stopAdRotate();
      return;
    }
    slot.hidden = false;
    this._renderAd(this._adIndex || 0);
    this._startAdRotate();
  },

  _renderAd(index) {
    const ads = this._ads || [];
    if (!ads.length) return;
    this._adIndex = ((index % ads.length) + ads.length) % ads.length;
    const ad = ads[this._adIndex];
    const img = document.getElementById('adImg');
    const link = document.getElementById('adLink');
    if (!img || !link) return;
    if (img.getAttribute('src') !== ad.image_url) img.src = ad.image_url;
    img.alt = ad.title || '广告';
    if (ad.link_url) {
      link.setAttribute('href', ad.link_url);
      link.setAttribute('target', '_blank');
      link.style.pointerEvents = '';
      link.style.cursor = 'pointer';
    } else {
      link.removeAttribute('href');
      link.removeAttribute('target');
      link.style.pointerEvents = 'none';
      link.style.cursor = 'default';
    }
    const dots = document.getElementById('adDots');
    if (dots) {
      dots.innerHTML = ads.length > 1 ? ads.map((a, i) =>
        '<button class="ad-dot' + (i === this._adIndex ? ' active' : '') +
        '" type="button" data-ad-dot="' + i + '" aria-label="广告 ' + (i + 1) + '"></button>').join('') : '';
      dots.querySelectorAll('[data-ad-dot]').forEach(b =>
        b.addEventListener('click', () => this.goAd(Number(b.getAttribute('data-ad-dot')))));
    }
  },

  goAd(index) {
    const ads = this._ads || [];
    if (ads.length < 2) return;
    const img = document.getElementById('adImg');
    if (!img) return;
    this._stopAdRotate();
    if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      this._renderAd(index);
    } else {
      img.classList.add('fade');
      setTimeout(() => {
        this._renderAd(index);
        img.classList.remove('fade');
      }, 180);
    }
    this._startAdRotate();
  },

  _startAdRotate() {
    if (this._adTimer || (this._ads || []).length < 2) return;
    this._adTimer = setInterval(() => {
      const slot = document.getElementById('adSlot');
      const dash = document.getElementById('section-dashboard');
      if (!slot || slot.hidden) return;
      if (dash && !dash.classList.contains('active')) return;
      if (document.hidden) return;
      this.goAd((this._adIndex || 0) + 1);
    }, 6000);
  },

  _stopAdRotate() {
    if (this._adTimer) {
      clearInterval(this._adTimer);
      this._adTimer = null;
    }
  },

  async loadTrafficFlags() {
    const tbody = document.getElementById('dpiTableBody');
    if (!tbody) return;
    const verdicts = {
      tls_no_sni: '无 SNI', tls_bad_sni: 'SNI 异常', tls_malformed: '伪 TLS',
      high_entropy: '高熵加密', udp_entropy: 'UDP 高熵',
    };
    const actions = {
      notified: '<span class="badge badge-warning">已标记</span>',
      disabled: '<span class="badge badge-error">已停用隧道</span>',
      banned: '<span class="badge badge-error">已封禁账号</span>',
    };
    try {
      const d = await this.api('GET', '/api/admin/traffic-flags?limit=200');
      const st = d.stats || {};
      const set = (id, v) => { const el = document.getElementById(id); if (el) el.textContent = v; };
      set('dpiStatTotal', st.total ?? 0);
      set('dpiStatDisabled', st.disabled ?? 0);
      set('dpiStatBanned', st.banned ?? 0);
      const flags = d.flags || [];
      const sig = JSON.stringify([st, flags]);
      if (sig === this._flagsSig) return;
      this._flagsSig = sig;
      if (!flags.length) {
        tbody.innerHTML = '<tr><td colspan="9"><div class="empty-state"><div class="empty-text">还没有命中记录</div>' +
          '<div class="empty-sub">节点安装最新脚本后才会启用被动检测</div></div></td></tr>';
        return;
      }
      tbody.innerHTML = flags.map(f => {
        const action = actions[f.action] || this.escapeHtml(f.action || '-');
        const canRestore = f.tunnel_id && (f.action === 'disabled' || f.action === 'banned');
        return '<tr>' +
          '<td class="mono cell-sub">' + this.escapeHtml(String(f.created_at || '').slice(0, 19)) + '</td>' +
          '<td class="mono">' + this.escapeHtml(f.node_id || '-') + '</td>' +
          '<td><div class="cell-main">' + this.escapeHtml(f.tunnel_name || f.tunnel_id || '-') + '</div>' +
            '<div class="cell-sub">' + this.escapeHtml(f.username || '-') + '</div></td>' +
          '<td class="mono">' + (f.port ?? '-') + '</td>' +
          '<td class="mono cell-sub">' + this.escapeHtml(f.peer || '-') + '</td>' +
          '<td>' + this.escapeHtml(verdicts[f.verdict] || f.verdict || '-') + '</td>' +
          '<td class="mono">' + (Number(f.entropy) || 0).toFixed(2) + '</td>' +
          '<td>' + action + '</td>' +
          '<td>' + (canRestore
            ? '<button class="btn btn-ghost btn-xs" data-dpi-restore="' + this.escapeHtml(f.tunnel_id) + '">恢复隧道</button>'
            : '-') + '</td>' +
        '</tr>';
      }).join('');
      tbody.querySelectorAll('[data-dpi-restore]').forEach(b =>
        b.addEventListener('click', () => this.restoreTunnel(b.getAttribute('data-dpi-restore'))));
    } catch (e) {
      tbody.innerHTML = '<tr><td colspan="9"><div class="empty-state"><div class="empty-text">加载失败</div></div></td></tr>';
    }
  },

  restoreTunnel(tunnelId) {
    this.showConfirm('恢复该隧道？恢复后用户可以重新获取配置并启动。', async () => {
      try {
        const d = await this.api('POST', '/api/admin/traffic-flags/reenable', { tunnel_id: tunnelId });
        this.showToast(d.message || '已恢复', 'success');
        this.loadTrafficFlags();
      } catch (e) { /* 已提示 */ }
    }, '恢复');
  },

  async loadAdminAds() {
    const box = document.getElementById('adAdminList');
    if (!box) return;
    try {
      const d = await this.api('GET', '/api/admin/ads');
      this._adminAds = d.ads || [];
      if (!this._adminAds.length) {
        box.innerHTML = '<div class="empty-state"><div class="empty-text">还没有广告</div>' +
          '<div class="empty-sub">上传一张图片，它会显示在用户控制台统计卡下方</div></div>';
        return;
      }
      box.innerHTML = this._adminAds.map(a => {
        const on = Number(a.enabled) === 1;
        return '<div class="ad-admin-row">' +
          '<img class="ad-admin-thumb" src="' + this.escapeHtml(a.image_url) + '" alt="" loading="lazy">' +
          '<div class="ad-admin-meta">' +
            '<div class="ad-admin-title">' + this.escapeHtml(a.title || '未命名广告') + '</div>' +
            '<div class="ad-admin-link">' + this.escapeHtml(a.link_url || '无跳转链接') +
              ' · 排序 ' + (a.sort_order ?? 0) + '</div>' +
          '</div>' +
          '<span class="badge ' + (on ? 'badge-success' : 'badge-muted') + '">' + (on ? '启用' : '停用') + '</span>' +
          '<div class="ad-admin-actions">' +
            '<button class="btn btn-ghost btn-sm" data-ad-edit="' + a.id + '">编辑</button>' +
            '<button class="btn btn-secondary btn-sm" data-ad-toggle="' + a.id + '">' + (on ? '停用' : '启用') + '</button>' +
            '<button class="btn btn-danger btn-sm" data-ad-del="' + a.id + '">删除</button>' +
          '</div></div>';
      }).join('');
      box.querySelectorAll('[data-ad-edit]').forEach(b =>
        b.addEventListener('click', () => this.editAd(Number(b.getAttribute('data-ad-edit')))));
      box.querySelectorAll('[data-ad-toggle]').forEach(b =>
        b.addEventListener('click', () => this.toggleAd(Number(b.getAttribute('data-ad-toggle')))));
      box.querySelectorAll('[data-ad-del]').forEach(b =>
        b.addEventListener('click', () => this.deleteAd(Number(b.getAttribute('data-ad-del')))));
    } catch (e) {
      box.innerHTML = '<div class="empty-state"><div class="empty-text">加载失败</div></div>';
    }
  },

  editAd(id) {
    const ad = (this._adminAds || []).find(a => Number(a.id) === Number(id));
    if (!ad) return;
    this._adEditId = ad.id;
    document.getElementById('adFormTitle').textContent = '编辑广告 #' + ad.id;
    document.getElementById('adTitle').value = ad.title || '';
    document.getElementById('adLinkUrl').value = ad.link_url || '';
    document.getElementById('adImageUrl').value = ad.image_url || '';
    document.getElementById('adSort').value = ad.sort_order ?? 0;
    document.getElementById('adEnabled').checked = Number(ad.enabled) === 1;
    this.adPreview(ad.image_url || '');
    document.getElementById('adStatus').textContent = '';
  },

  adPreview(url) {
    const box = document.getElementById('adPreview');
    const img = document.getElementById('adPreviewImg');
    if (!box || !img) return;
    if (url) {
      img.src = url;
      box.hidden = false;
    } else {
      img.removeAttribute('src');
      box.hidden = true;
    }
  },

  resetAdForm() {
    this._adEditId = null;
    const title = document.getElementById('adFormTitle');
    if (title) title.textContent = '新增广告';
    ['adTitle', 'adLinkUrl', 'adImageUrl'].forEach(id => {
      const el = document.getElementById(id);
      if (el) el.value = '';
    });
    const sort = document.getElementById('adSort'); if (sort) sort.value = '0';
    const enabled = document.getElementById('adEnabled'); if (enabled) enabled.checked = true;
    const status = document.getElementById('adStatus'); if (status) status.textContent = '';
    const file = document.getElementById('adImageFile'); if (file) file.value = '';
    this.adPreview('');
  },

  async adUpload(input) {
    const file = input && input.files && input.files[0];
    if (!file) return;
    const status = document.getElementById('adStatus');
    if (file.size > 4 * 1024 * 1024) {
      if (status) status.textContent = '图片不能超过 4MB';
      input.value = '';
      return;
    }
    if (status) status.textContent = '上传中…';
    const fd = new FormData();
    fd.append('image', file);
    try {
      const res = await fetch('/api/admin/ads/upload', {
        method: 'POST', body: fd, credentials: 'same-origin',
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.success) throw new Error(data.message || '上传失败');
      document.getElementById('adImageUrl').value = data.url;
      this.adPreview(data.url);
      if (status) status.textContent = '图片已上传';
      input.value = '';
    } catch (e) {
      if (status) status.textContent = (e && e.message) || '上传失败';
    }
  },

  async saveAd() {
    const status = document.getElementById('adStatus');
    const image = document.getElementById('adImageUrl').value.trim();
    if (!image) {
      if (status) status.textContent = '请先上传图片或填写图片地址';
      return;
    }
    const payload = {
      title: document.getElementById('adTitle').value.trim(),
      image_url: image,
      link_url: document.getElementById('adLinkUrl').value.trim(),
      sort_order: Number(document.getElementById('adSort').value) || 0,
      enabled: document.getElementById('adEnabled').checked ? 1 : 0,
    };
    const btn = document.getElementById('adSaveBtn');
    if (btn) btn.disabled = true;
    try {
      if (this._adEditId) await this.api('PUT', '/api/admin/ads/' + this._adEditId, payload);
      else await this.api('POST', '/api/admin/ads', payload);
      this.showToast('广告已保存', 'success');
      this.resetAdForm();
      this.loadAdminAds();
      this.loadAds();
    } catch (e) {
      if (status) status.textContent = (e && e.message) || '保存失败';
    } finally {
      if (btn) btn.disabled = false;
    }
  },

  async toggleAd(id) {
    const ad = (this._adminAds || []).find(a => Number(a.id) === Number(id));
    if (!ad) return;
    try {
      await this.api('PUT', '/api/admin/ads/' + id, {
        enabled: Number(ad.enabled) === 1 ? 0 : 1,
      });
      this.loadAdminAds();
      this.loadAds();
    } catch (e) { /* 已提示 */ }
  },

  deleteAd(id) {
    this.showConfirm('确定删除这条广告？', async () => {
      try {
        await this.api('DELETE', '/api/admin/ads/' + id);
        this.showToast('已删除', 'success');
        if (Number(this._adEditId) === Number(id)) this.resetAdForm();
        this.loadAdminAds();
        this.loadAds();
      } catch (e) { /* 已提示 */ }
    }, '删除广告', true);
  },

  async loadTunnels() {
    const tbody = document.getElementById('tunnelTableBody');
    try {
      const data = await this.api('GET', '/api/tunnels');
      const tunnels = data.tunnels ?? data ?? [];
      this._tunnels = tunnels;
      const sig = JSON.stringify(tunnels.map(t => [t.tunnel_id, t.status, t.disabled, t.name, t.remote_port, t.local_ip, t.local_port, t.node_host, t.traffic_up, t.traffic_down, t.backup_node_id, t.backup_node_name, t.proxy_protocol]));
      if (sig === this._tunnelsSig) return;
      this._tunnelsSig = sig;
      if (!tunnels.length) {
        tbody.innerHTML = '<tr class="empty-row"><td colspan="8"><div class="empty-state"><div class="empty-text">还没有隧道</div><div class="empty-sub">创建第一条隧道，把内网服务发布到公网。配置可下载，客户端也能一键安装。</div><div class="empty-actions"><button class="btn btn-primary btn-sm" type="button" onclick="appState.showCreateTunnel()">创建第一条隧道</button><a class="btn btn-secondary btn-sm" href="/docs" target="_blank" rel="noopener">查看使用文档</a></div></div></td></tr>';
        return;
      }
      tbody.innerHTML = tunnels.map(t => {
        const online = t.status === 'online' || t.status === 'running';
        const status = Number(t.disabled) === 1
          ? '<span class="badge badge-error">风控停用</span>'
          : (online
              ? '<span class="badge badge-success"><span class="dot dot-success"></span>在线</span>'
              : '<span class="badge badge-muted"><span class="dot dot-muted"></span>离线</span>');
        const up = this.fmtBytes(Number(t.traffic_up) || 0);
        const down = this.fmtBytes(Number(t.traffic_down) || 0);
        return '<tr>' +
          '<td data-label="隧道"><div class="cell-main">' + this.escapeHtml(t.name || '-') + '</div>' +
            '<div class="cell-sub">#' + this.escapeHtml(t.tunnel_id ?? t.id ?? '-') +
              (t.custom_domain ? ' · ' + this.escapeHtml(t.custom_domain) : '') +
              (t.proxy_protocol ? ' · Proxy Protocol ' + this.escapeHtml(String(t.proxy_protocol).toUpperCase()) : '') +
              (t.backup_node_id ? ' · 备用 ' + this.escapeHtml(t.backup_node_name || t.backup_node_id) : '') + '</div></td>' +
          '<td data-label="类型"><span class="type-tag">' + this.escapeHtml((t.type || '-').toUpperCase()) + '</span></td>' +
          '<td data-label="本地地址"><span class="mono">' + this.escapeHtml((t.local_ip || '127.0.0.1') + ':' + (t.local_port ?? '')) + '</span></td>' +
          '<td data-label="远程端口" class="mono">' + (t.remote_port ?? '-') + '</td>' +
          '<td data-label="节点">' + this.escapeHtml(t.node_host ? (t.node_host + (t.node_port ? ':' + t.node_port : '')) : (t.node_name || t.node || '自动')) + '</td>' +
          '<td data-label="累计流量"><span class="traffic-pair" title="上行 / 下行累计"><span>↑ ' + up + '</span><span>↓ ' + down + '</span></span></td>' +
          '<td data-label="状态">' + status + '</td>' +
          '<td data-label="操作"><div class="btn-group row-actions">' +
            '<button class="btn btn-ghost btn-xs" type="button" onclick="appState.showConfig(\'' + this.escapeHtml(t.tunnel_id ?? t.id) + '\')">配置</button>' +
            '<button class="btn btn-ghost btn-xs" type="button" onclick="appState.editTunnel(\'' + this.escapeHtml(t.tunnel_id ?? t.id) + '\')">编辑</button>' +
            '<button class="btn btn-danger btn-xs" type="button" onclick="appState.confirmDeleteTunnel(\'' + this.escapeHtml(t.tunnel_id ?? t.id) + '\')">删除</button>' +
          '</div></td>' +
        '</tr>';
      }).join('');
    } catch (e) {
      tbody.innerHTML = '<tr class="empty-row"><td colspan="8"><div class="empty-state"><div class="empty-text">隧道列表加载失败</div><div class="empty-sub">请检查网络后重试。</div><div class="empty-actions"><button class="btn btn-secondary btn-sm" type="button" onclick="appState.loadTunnels()">重新加载</button></div></div></td></tr>';
    }
  },

  // ===== 节点展示辅助（节点选择器 / 列表共用） =====
  _nodeCpu(n) {
    const s = (n && n.stats) || {};
    const raw = s.cpu_usage != null ? s.cpu_usage : (n && n.cpu_usage);
    const v = Number(raw);
    return Number.isFinite(v) ? v : 0;
  },

  _nodeMem(n) {
    const s = (n && n.stats) || {};
    const raw = s.memory_usage != null ? s.memory_usage : (n && n.memory_usage);
    const v = Number(raw);
    return Number.isFinite(v) ? v : 0;
  },

  _nodeLatencyText(n) {
    const raw = n && n.latency_ms;
    if (raw === null || raw === undefined || raw === '') return '未测';
    const v = Number(raw);
    if (!Number.isFinite(v)) return '未测';
    if (v < 0) return '不可达';
    return (v >= 100 ? v.toFixed(0) : v.toFixed(1)) + ' ms';
  },

  _nodeLatencyValue(n) {
    const raw = n && n.latency_ms;
    if (raw === null || raw === undefined || raw === '') return Infinity;
    const v = Number(raw);
    return Number.isFinite(v) && v > 0 ? v : Infinity;
  },

  _nodeExpired(n) {
    const raw = String((n && n.expires_at) || '').trim();
    if (!raw) return false;
    const m = raw.match(/^(\d{4})-(\d{2})-(\d{2})/);
    if (m) {
      const day = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
      if (!Number.isNaN(day.getTime())) return day.getTime() < new Date().setHours(0, 0, 0, 0);
    }
    const t = Date.parse(raw.replace(' ', 'T'));
    return Number.isFinite(t) && t < Date.now();
  },

  _nodeSummaryText(value) {
    const n = (this._nodeOptionsCache || {})[String(value)];
    if (!n) return '';
    const region = String(n.region || '').trim() || '未标注地区';
    const parts = [
      '当前节点：' + (n.name || n.node_id),
      region,
      Number(n.is_overseas) === 1 ? '海外节点' : '',
      '延迟 ' + this._nodeLatencyText(n),
      'CPU ' + this._nodeCpu(n).toFixed(1) + '%',
      '内存 ' + this._nodeMem(n).toFixed(1) + '%',
      n.bandwidth_mbps ? '带宽 ' + n.bandwidth_mbps + ' Mbps' : ''
    ].filter(Boolean);
    return parts.join(' · ');
  },

  async nodeOptions() {
    try {
      const data = await this.api('GET', '/api/nodes');
      const list = (data.nodes || [])
        .filter(n => {
          const audit = n.audit_status || (Number(n.approved) === 1 ? 'approved' : 'pending');
          return audit === 'approved';
        })
        .filter(n => !this._nodeExpired(n));
      const onlineRank = n => (n.status === 'online' || n.status === 'active') ? 0 : 1;
      list.sort((a, b) =>
        onlineRank(a) - onlineRank(b)
        || this._nodeLatencyValue(a) - this._nodeLatencyValue(b)
        || this._nodeCpu(a) - this._nodeCpu(b));
      this._nodeOptionsCache = {};
      return list.map(n => {
        const online = onlineRank(n) === 0;
        const region = String(n.region || '').trim();
        const overseas = Number(n.is_overseas) === 1;
        const latency = this._nodeLatencyText(n);
        const hasLatency = n.latency_ms !== null && n.latency_ms !== undefined && n.latency_ms !== ''
          && Number.isFinite(Number(n.latency_ms)) && Number(n.latency_ms) >= 0;
        const cpu = this._nodeCpu(n);
        const mem = this._nodeMem(n);
        const st = n.stats || {};
        const labelParts = [n.name || n.node_id];
        if (region) labelParts.push(region);
        if (overseas) labelParts.push('海外');
        if (hasLatency) labelParts.push(latency);
        labelParts.push('CPU ' + cpu.toFixed(0) + '%');
        const meta = [
          '在线状态 ' + (online ? '在线' : '离线'),
          '延迟 ' + latency,
          '负载 CPU ' + cpu.toFixed(0) + '% · 内存 ' + mem.toFixed(0) + '%',
          region ? '地区 ' + region : '',
          n.bandwidth_mbps ? '带宽 ' + n.bandwidth_mbps + ' Mbps' : '',
          '客户端 ' + (st.client_count ?? 0),
          '允许端口 ' + (n.allowed_ports || '不限'),
          n.heartbeat_age != null ? '心跳 ' + this.fmtAgo(n.heartbeat_age) : '',
        ].filter(Boolean).join(' · ');
        this._nodeOptionsCache[String(n.node_id)] = n;
        return {
          value: n.node_id,
          label: labelParts.join(' · '),
          desc: n.description || '',
          meta: meta,
          badge: online ? '在线' : '离线',
          badgeClass: online ? 'badge-success' : 'badge-muted',
        };
      });
    } catch (e) { this._nodeOptionsCache = {}; return []; }
  },

  async showCreateTunnel() {
    const nodes = await this.nodeOptions();
    const backupOptions = [{ value: '', label: '不启用（不自动回源）' }].concat(
      nodes.map(n => ({ value: n.value, label: n.label + (n.badge ? ' · ' + n.badge : '') })));
    this.showForm('创建隧道', [
      { name: 'name', label: '隧道名称', placeholder: '例如 minecraft-server', required: true },
      { name: 'type', label: '类型', type: 'picker', value: 'tcp', options: [
        { value: 'tcp', label: 'TCP', desc: '最通用，适合 SSH、数据库、游戏等' },
        { value: 'udp', label: 'UDP', desc: '适合游戏联机、DNS、语音等 UDP 服务' },
        { value: 'http', label: 'HTTP', desc: '通过域名访问，适合网站、Web 服务' },
        { value: 'https', label: 'HTTPS', desc: '通过域名访问并启用 TLS，适合 HTTPS 服务' }] },
      { name: 'local_ip', label: '本地地址', placeholder: '127.0.0.1', value: '127.0.0.1' },
      { name: 'local_port', label: '本地端口', placeholder: '例如 80', type: 'number', integer: true, min: 1, max: 65535, required: true },
      { name: 'remote_port', label: '远程端口（留空自动分配）', placeholder: '留空自动分配', type: 'number', integer: true, min: 1, max: 65535 },
      { name: 'node_id', label: '节点', type: 'picker', options: nodes, required: nodes.length > 0, placeholder: nodes.length ? '点击选择节点' : '暂无可用节点',
        summary: (v) => this._nodeSummaryText(v) },
      { name: 'custom_domain', label: '自定义域名', placeholder: '例如 app.example.com', showWhen: { field: 'type', values: ['http', 'https'] }, hint: '仅 HTTP/HTTPS 隧道可用。域名需先在 DNS 中解析到节点。' },
      { name: 'proxy_protocol', label: 'Proxy Protocol（真实访客 IP）', type: 'select', value: '', options: [
        { value: '', label: '不启用' }, { value: 'v1', label: 'v1' }, { value: 'v2', label: 'v2' }],
        showWhen: { field: 'type', values: ['tcp', 'udp', 'https'] },
        hint: '仅 TCP / UDP / HTTPS 可用；启用后 frps 会把真实访客 IP 透传给后端，后端需支持 PROXY protocol（HTTP 隧道不支持）。' },
      { name: 'backup_node_id', label: '备用节点（离线自动回源，可选）', type: 'select',
        options: backupOptions, value: '', excludeFrom: 'node_id',
        showWhen: { field: 'type', values: ['http', 'https'] },
        hint: '仅 HTTP/HTTPS + 自定义域名可用：主节点离线时自动把域名 A 记录切到备用节点，恢复后切回。主备节点需使用同一 FRP Token，且面板已配置 Cloudflare。' },
    ], async (data) => {
      try {
        const isWeb = data.type === 'http' || data.type === 'https';
        const body = {
          name: data.name,
          type: data.type,
          local_ip: data.local_ip || '127.0.0.1',
          local_port: parseInt(data.local_port, 10),
          node_id: data.node_id || undefined
        };
        if (data.custom_domain) body.custom_domain = data.custom_domain.trim();
        if (data.type !== 'http') body.proxy_protocol = data.proxy_protocol || '';
        if (isWeb && data.backup_node_id) body.backup_node_id = data.backup_node_id;
        if (data.remote_port) body.remote_port = parseInt(data.remote_port, 10);
        if (!body.remote_port) {
          try {
            const nodeQ = body.node_id && body.node_id !== 'auto'
              ? '?node_id=' + encodeURIComponent(body.node_id) : '';
            const rp = await this.api('GET', '/api/random-port' + nodeQ);
            body.remote_port = rp.port ?? rp.remote_port;
          } catch (e) { /* 服务端兜底 */ }
        }
        await this.api('POST', '/api/tunnels', body);
        this.showToast('隧道创建成功', 'success');
        this.loadTunnels();
        this.loadDashboard();
      } catch (e) { throw e; }
    });
  },

  async editTunnel(id) {
    try {
      const data = await this.api('GET', '/api/tunnels');
      const tunnels = data.tunnels ?? data ?? [];
      const tn = tunnels.find(x => String(x.tunnel_id ?? x.id) === String(id));
      if (!tn) { this.showToast('未找到隧道', 'error'); return; }
      const nodes = await this.nodeOptions();
      const currentNode = String(tn.node_id || 'auto');
      const nodeChoices = [{ value: 'auto', label: '自动选择', desc: '由面板从可用节点中自动分配', badge: '推荐' }].concat(nodes);
      const currentType = ['tcp', 'udp', 'http', 'https'].includes(String(tn.type || '').toLowerCase())
        ? String(tn.type).toLowerCase() : 'tcp';
      const backupOptions = [{ value: '', label: '不启用（不自动回源）' }].concat(
        nodes.map(n => ({ value: n.value, label: n.label + (n.badge ? ' · ' + n.badge : '') })));
      this.showForm('编辑隧道', [
        { name: 'name', label: '隧道名称', value: tn.name || '', required: true },
        { name: 'type', label: '类型', type: 'select', value: currentType, options: [
          { value: 'tcp', label: 'TCP' }, { value: 'udp', label: 'UDP' },
          { value: 'http', label: 'HTTP' }, { value: 'https', label: 'HTTPS' }] },
        { name: 'local_ip', label: '本地地址', value: tn.local_ip || '127.0.0.1' },
        { name: 'local_port', label: '本地端口', type: 'number', integer: true, min: 1, max: 65535, required: true, value: tn.local_port || '' },
        { name: 'remote_port', label: '远程端口', type: 'number', integer: true, min: 1, max: 65535, required: true, value: tn.remote_port || '' },
        { name: 'node_id', label: '节点', type: 'picker', value: currentNode, options: nodeChoices,
          summary: (v) => this._nodeSummaryText(v) },
        { name: 'custom_domain', label: '自定义域名', value: tn.custom_domain || '', showWhen: { field: 'type', values: ['http', 'https'] }, hint: '仅 HTTP/HTTPS 隧道可用。域名需先在 DNS 中解析到节点。' },
        { name: 'proxy_protocol', label: 'Proxy Protocol（真实访客 IP）', type: 'select',
          value: ['v1', 'v2'].includes(String(tn.proxy_protocol || '').toLowerCase()) ? String(tn.proxy_protocol).toLowerCase() : '',
          options: [
            { value: '', label: '不启用' }, { value: 'v1', label: 'v1' }, { value: 'v2', label: 'v2' }],
          showWhen: { field: 'type', values: ['tcp', 'udp', 'https'] },
          hint: '仅 TCP / UDP / HTTPS 可用；启用后 frps 会把真实访客 IP 透传给后端，后端需支持 PROXY protocol（HTTP 隧道不支持）。' },
        { name: 'backup_node_id', label: '备用节点（离线自动回源，可选）', type: 'select',
          options: backupOptions, value: tn.backup_node_id || '', excludeFrom: 'node_id',
          showWhen: { field: 'type', values: ['http', 'https'] },
          hint: '仅 HTTP/HTTPS + 自定义域名可用：主节点离线时自动把域名 A 记录切到备用节点，恢复后切回。主备节点需使用同一 FRP Token，且面板已配置 Cloudflare。' },
      ], async (d) => {
        try {
          const isWeb = d.type === 'http' || d.type === 'https';
          await this.api('PUT', '/api/tunnels/' + encodeURIComponent(id), {
            name: d.name,
            type: d.type || currentType,
            local_ip: d.local_ip || '127.0.0.1',
            local_port: parseInt(d.local_port, 10),
            remote_port: d.remote_port ? parseInt(d.remote_port, 10) : undefined,
            node_id: d.node_id || undefined,
            custom_domain: (d.custom_domain || '').trim(),
            proxy_protocol: d.type === 'http' ? '' : (d.proxy_protocol || ''),
            backup_node_id: isWeb ? (d.backup_node_id || '') : ''
          });
          this.showToast('隧道更新成功', 'success');
          this.loadTunnels();
        } catch (e) { /* 已提示 */ }
      });
    } catch (e) { /* 已提示 */ }
  },

  confirmDeleteTunnel(id) {
    this.tunnelToDelete = id;
    this.showConfirm('确定要删除这条隧道吗？删除后公网地址立即失效，此操作不可恢复。', () => {
      this.api('DELETE', '/api/tunnels/' + encodeURIComponent(this.tunnelToDelete)).then(() => {
        this.showToast('隧道已删除', 'success');
        this.loadTunnels();
        this.loadDashboard();
      }).catch(() => {});
    }, '删除隧道', true);
  },

  _setConfigProxy(proxyProtocol) {
    const extra = document.getElementById('configProxyExtra');
    const info = document.getElementById('configProxyInfo');
    if (!extra || !info) return;
    const pp = String(proxyProtocol || '').trim();
    if (pp) {
      info.textContent = 'Proxy Protocol：' + pp.toUpperCase() + '（frps 会把真实访客 IP 透传给后端，后端需支持 PROXY protocol）';
      extra.style.display = '';
    } else {
      info.textContent = '';
      extra.style.display = 'none';
    }
  },

  showConfig(id) {
    document.getElementById('configContent').textContent = '加载中...';
    this.openOverlay('configModal', '.modal-close');
    this.tunnelToConfig = id;
    const metaExtra = document.getElementById('configMetaExtra');
    const backupInfo = document.getElementById('configBackupInfo');
    const tn = (this._tunnels || []).find(x => String(x.tunnel_id ?? x.id) === String(id));
    if (metaExtra && backupInfo) {
      if (tn && tn.backup_node_id) {
        backupInfo.textContent = '主节点：' + (tn.node_name || tn.node_host || tn.node_id || '自动') +
          ' · 备用节点（离线自动回源）：' + (tn.backup_node_name || tn.backup_node_id);
        metaExtra.style.display = '';
      } else {
        backupInfo.textContent = '';
        metaExtra.style.display = 'none';
      }
    }
    this._setConfigProxy(tn && tn.proxy_protocol);
    const btn = document.getElementById('installScriptBtn');
    if (btn) btn.href = '/api/tunnels/' + encodeURIComponent(id) + '/install.sh';
    const linuxEl = document.getElementById('deployLinux');
    const winEl = document.getElementById('deployWindows');
    if (linuxEl) linuxEl.textContent = '加载中...';
    if (winEl) winEl.textContent = '加载中...';
    this.loadDeploy(id);
    this.api('GET', '/api/tunnels/' + encodeURIComponent(id) + '/config').then(data => {
      document.getElementById('configContent').textContent =
        data.toml ?? data.config ?? data.content ?? JSON.stringify(data, null, 2);
      if (data && data.proxy_protocol && !(tn && tn.proxy_protocol)) {
        this._setConfigProxy(data.proxy_protocol);
      }
    }).catch(() => {
      document.getElementById('configContent').textContent = '获取配置失败';
    });
  },

  async loadDeploy(id) {
    try {
      const data = await this.api('GET', '/api/tunnels/' + encodeURIComponent(id) + '/deploy');
      this._deployCmds = { linux: data.linux || '', windows: data.windows || '' };
      const linuxEl = document.getElementById('deployLinux');
      const winEl = document.getElementById('deployWindows');
      if (linuxEl) linuxEl.textContent = data.linux || '生成失败';
      if (winEl) winEl.textContent = data.windows || '生成失败';
    } catch (e) {
      const linuxEl = document.getElementById('deployLinux');
      const winEl = document.getElementById('deployWindows');
      if (linuxEl) linuxEl.textContent = '生成失败，请刷新后重试';
      if (winEl) winEl.textContent = '生成失败，请刷新后重试';
    }
  },

  copyDeploy(kind) {
    const cmd = (this._deployCmds || {})[kind] || '';
    if (!cmd) return;
    this.copyText(cmd);
  },

  closeConfig() {
    this.closeOverlay('configModal');
    this.tunnelToConfig = null;
  },

  copyConfig() {
    this.copyText(document.getElementById('configContent').textContent);
  },

  // ================================================================
  //  节点
  // ================================================================
  async loadNodes() {
    const grid = document.getElementById('nodeGrid');
    try {
      const data = await this.api('GET', '/api/nodes');
      const nodes = data.nodes ?? data ?? [];
      const isAdmin = !!data.is_admin;
      const sum = data.summary || {};
      const setSum = (id, v) => { const el = document.getElementById(id); if (el) el.textContent = v; };
      setSum('nodeSumTunnels', this.fmtNum(sum.online_tunnels ?? 0));
      setSum('nodeSumClients', this.fmtNum(sum.clients ?? 0));
      try {
        const st = await this.api('GET', '/api/nodes/stats');
        document.getElementById('nodeStatOnline').textContent = st.online_nodes ?? 0;
        document.getElementById('nodeStatOffline').textContent = st.offline_nodes ?? 0;
        document.getElementById('nodeStatTotal').textContent = st.total_nodes ?? nodes.length;
      } catch (e) {
        const online = nodes.filter(n => n.status === 'online').length;
        document.getElementById('nodeStatOnline').textContent = online;
        document.getElementById('nodeStatOffline').textContent = nodes.length - online;
        document.getElementById('nodeStatTotal').textContent = nodes.length;
      }
      this._bindNodeActions(grid, (attr, val) => {
        if (attr === 'data-node-detail') this.nodeDetail(val);
        if (attr === 'data-node-rename') this.editNodeName(val);
        if (attr === 'data-node-delete') this.confirmDeleteNode(val);
      });
      if (!nodes.length) {
        grid.innerHTML = '<div class="empty-state empty-card">' +
          '<div class="empty-text">暂无节点</div>' +
          '<div class="empty-sub">节点未出现？在节点服务器上执行 <span class="mono">curl -m 5 ' + this.escapeHtml(location.origin) + '/api/nodes</span>：' +
          '返回 <span class="mono">{"error":"未登录"}</span> 说明网络已通；超时或拒绝 → 面板需以 0.0.0.0 监听并放行 3592 端口。</div>' +
          '<div class="empty-actions"><button class="btn btn-secondary btn-sm" type="button" onclick="appState.loadNodes()">重新检查节点</button><a class="btn btn-ghost btn-sm" href="/docs" target="_blank" rel="noopener">查看接入文档</a></div></div>';
        return;
      }
      await this._patchNodeCards(grid, nodes, (n) => {
        const audit = n.audit_status || (Number(n.approved) === 1 ? 'approved' : 'pending');
        const approved = audit === 'approved';
        const isOnline = n.status === 'online' || n.status === 'active';
        const badge = audit === 'pending'
          ? '<span class="badge badge-warning">待审核</span>'
          : audit === 'rejected'
            ? '<span class="badge badge-error">已驳回</span>'
            : (isOnline
              ? '<span class="badge badge-success"><span class="dot dot-success"></span>在线</span>'
              : '<span class="badge badge-muted"><span class="dot dot-muted"></span>离线</span>');
        const s = n.stats || {};
        const meta = [
          ['今日上传', this.fmtBytes(s.daily_upload ?? 0)],
          ['今日下载', this.fmtBytes(s.daily_download ?? 0)],
          ['客户端数', this.fmtNum(s.client_count ?? 0)],
          ['在线隧道', this.fmtNum(n.running_tunnels ?? 0)],
          ['地区', (n.region || '-') + (Number(n.is_overseas) === 1 ? ' · 海外' : '')],
          ['延迟', this._nodeLatencyText(n)],
          ['带宽', n.bandwidth_mbps ? n.bandwidth_mbps + ' Mbps' : '-'],
          ['CPU占用', this._nodeCpu(n).toFixed(2) + '%'],
          ['内存占用', this._nodeMem(n).toFixed(2) + '%'],
          ['上行', this.fmtSpeed(s.upload_speed)],
          ['允许端口', n.allowed_ports || '不限'],
          ['有效期', n.expires_at ? (String(n.expires_at).slice(0, 10) + (this._nodeExpired(n) ? '（已过期）' : '')) : '长期'],
          ['心跳', n.heartbeat_age != null ? this.fmtAgo(n.heartbeat_age) : '-'],
        ];
        return '<div class="node-card__top"><div>' +
            '<div class="node-name">' + this.escapeHtml(n.name || 'Node #' + n.id) + '</div>' +
            '<div class="node-addr mono">' + this.escapeHtml(n.host ? (n.host + (n.port ? ':' + n.port : '')) : '节点地址已隐藏') + '</div>' +
            (n.description ? '<div class="cell-sub" style="margin-top:4px;">' + this.escapeHtml(n.description) + '</div>' : '') +
          '</div>' + badge + '</div>' +
          '<dl class="node-meta">' + meta.map(m =>
            '<div><dt>' + m[0] + '</dt><dd>' + this.escapeHtml(m[1]) + '</dd></div>').join('') + '</dl>' +
          '<div class="node-actions">' +
            '<button class="btn btn-ghost btn-sm" data-node-detail="' + this.escapeHtml(n.node_id) + '">详情</button>' +
            (isAdmin
              ? '<button class="btn btn-ghost btn-sm" data-node-rename="' + this.escapeHtml(n.node_id) + '">改名</button>' +
                '<button class="btn btn-danger btn-sm" data-node-delete="' + this.escapeHtml(n.node_id) + '">删除</button>'
              : '') +
          '</div>';
      });
    } catch (e) {
      // 自动刷新失败时保留旧内容，不闪烁成错误页
      if (!grid.querySelector('[data-node-id]')) {
        grid.innerHTML = '<div class="empty-state"><div class="empty-text">加载节点失败</div></div>';
      }
    }
  },

  _bindNodeActions(root, handler) {
    // 事件委托：自动刷新替换卡片内容后无需重新绑定
    root._cfrpNodeHandler = handler;
    if (root._cfrpNodeBound) return;
    root._cfrpNodeBound = true;
    root.addEventListener('click', (e) => {
      const goto = e.target.closest('[data-goto]');
      if (goto && root.contains(goto)) {
        e.preventDefault();
        this.switchSection(goto.getAttribute('data-goto'));
        return;
      }
      const btn = e.target.closest('[data-node-detail],[data-node-rename],[data-node-delete]');
      if (!btn || !root.contains(btn)) return;
      const val = btn.getAttribute('data-node-detail') || btn.getAttribute('data-node-rename')
        || btn.getAttribute('data-node-delete');
      const attr = btn.hasAttribute('data-node-detail') ? 'data-node-detail'
        : btn.hasAttribute('data-node-rename') ? 'data-node-rename' : 'data-node-delete';
      (root._cfrpNodeHandler || handler)(attr, val);
    });
  },

  async _patchNodeCards(grid, items, render) {
    // 无感刷新：按节点 ID 就地更新，内容未变不碰 DOM；正在悬停/聚焦的卡片延后一轮
    if (items.length) {
      grid.querySelectorAll(':scope > .empty-state, :scope > .loading').forEach(el => el.remove());
    }
    const existing = new Map();
    grid.querySelectorAll(':scope > [data-node-id]').forEach(c => existing.set(c.getAttribute('data-node-id'), c));
    const seen = new Set();
    items.forEach(n => {
      const id = String(n.node_id ?? n.id);
      seen.add(id);
      const html = render(n);
      let card = existing.get(id);
      if (!card) {
        card = document.createElement('div');
        card.className = 'node-card';
        card.setAttribute('data-node-id', id);
        card.innerHTML = html;
        card._cfrpHtml = html;
        grid.appendChild(card);
        return;
      }
      if (card._cfrpHtml === html) return;
      if (card.matches(':hover') || card.contains(document.activeElement)) return;
      card.innerHTML = html;
      card._cfrpHtml = html;
    });
    existing.forEach((card, id) => { if (!seen.has(id)) card.remove(); });
  },

  nodeDetail(nodeId) {
    this.api('GET', '/api/nodes').then(data => {
      const nodes = data.nodes ?? data ?? [];
      const n = nodes.find(x => x.node_id === nodeId || String(x.id) === String(nodeId));
      if (!n) { this.showToast('未找到节点', 'error'); return; }
      const s = n.stats || {};
      this.showForm('节点详情', [
        { name: 'node_id', label: '节点 ID', value: n.node_id ?? '-', readonly: true },
        { name: 'name', label: '名称', value: (n.name || '-') + (Number(n.is_overseas) === 1 ? '（海外节点）' : ''), readonly: true },
        { name: 'address', label: '地址', value: (n.host ? (n.host + (n.port ? ':' + n.port : '')) : (n.address || '-')), readonly: true },
        { name: 'region', label: '地区', value: n.region || '-', readonly: true },
        { name: 'status', label: '状态', value: (Number(n.approved) === 1 ? (n.status === 'online' ? '在线' : '离线') : '待审核'), readonly: true },
        { name: 'latency', label: '延迟', value: this._nodeLatencyText(n), readonly: true },
        { name: 'bandwidth', label: '带宽', value: n.bandwidth_mbps ? n.bandwidth_mbps + ' Mbps' : '-', readonly: true },
        { name: 'admin_port', label: '管理端口', value: n.admin_port ? String(n.admin_port) : '自动', readonly: true },
        { name: 'allowed_ports', label: '允许端口', value: n.allowed_ports || '不限', readonly: true },
        { name: 'expires', label: '有效期', value: n.expires_at ? String(n.expires_at).slice(0, 10) + (this._nodeExpired(n) ? '（已过期）' : '') : '长期', readonly: true },
        { name: 'cpu', label: 'CPU 占用', value: this._nodeCpu(n).toFixed(1) + '%', readonly: true },
        { name: 'memory', label: '内存占用', value: this._nodeMem(n).toFixed(1) + '%', readonly: true },
        { name: 'clients', label: '在线客户端', value: s.client_count ?? 0, readonly: true },
        { name: 'created', label: '创建时间', value: n.created_at || '-', readonly: true },
      ], () => {}, { submit: false });
    }).catch(() => {});
  },

  editNodeName(nodeId) {
    this.showForm('修改节点名称', [
      { name: 'name', label: '节点名称', placeholder: '新名称', required: true },
    ], async (data) => {
      try {
        await this.api('PUT', '/api/nodes/' + encodeURIComponent(nodeId) + '/name', { name: data.name });
        this.showToast('节点名称已更新', 'success');
        this.loadNodes();
        if (this.currentSection === 'admin') this.loadAdminNodes();
      } catch (e) { throw e; }
    });
  },

  async adminEditNodeMeta(id) {
    let node = (this.adminNodesData || []).find(n => String(n.node_id) === String(id));
    if (!node) {
      try {
        const data = await this.api('GET', '/api/nodes');
        const nodes = data.nodes ?? data ?? [];
        node = nodes.find(n => String(n.node_id) === String(id)) || {};
      } catch (e) { node = {}; }
    }
    this.showForm('编辑节点 · ' + (node.name || id), [
      { name: 'description', label: '节点描述', type: 'textarea', value: node.description || '',
        placeholder: '展示给用户的说明，例如线路、带宽、用途' },
      { name: 'region', label: '地区', value: node.region || '', placeholder: '例如：香港 / 日本 / 青岛' },
      { name: 'bandwidth_mbps', label: '带宽 Mbps', type: 'number', value: node.bandwidth_mbps ?? 0 },
      { name: 'admin_port', label: '管理端口（0 = 自动）', type: 'number', value: node.admin_port ?? 0 },
      { name: 'allowed_ports', label: '允许的远程端口（留空不限）', value: node.allowed_ports || '',
        placeholder: '例如 10000-20000,30000' },
      { name: 'expires_at', label: '节点有效期（留空长期）', value: node.expires_at ? String(node.expires_at).slice(0, 10) : '',
        placeholder: '例如 2026-12-31' },
      { name: 'is_overseas', label: '海外节点', type: 'select', value: Number(node.is_overseas) === 1 ? '1' : '0',
        options: [{ value: '0', label: '否' }, { value: '1', label: '是（海外）' }] },
    ], async (data) => {
      const res = await this.api('PUT', '/api/nodes/' + encodeURIComponent(id) + '/meta', {
        description: (data.description || '').trim(),
        region: (data.region || '').trim(),
        bandwidth_mbps: Math.max(0, parseInt(data.bandwidth_mbps, 10) || 0),
        admin_port: Math.max(0, Math.min(65535, parseInt(data.admin_port, 10) || 0)),
        allowed_ports: (data.allowed_ports || '').trim(),
        expires_at: (data.expires_at || '').trim(),
        is_overseas: Number(data.is_overseas) === 1 ? 1 : 0,
      });
      this.showToast(res.message || '节点信息已更新', 'success');
      this.loadAdminNodes();
      this.loadAdminDonations();
      this.loadNodes();
    });
  },

  async approveNode(nodeId, approved) {
    try {
      const res = await this.api('PUT', '/api/nodes/' + encodeURIComponent(nodeId) + '/approve', { approved: approved });
      this.showToast(res.message || (approved ? '节点已通过审核' : '已取消该节点的审核'), 'success');
      this.loadAdminNodes();
      this.loadAdminDonations();
      this.loadNodes();
    } catch (e) { /* 已提示 */ }
  },

  confirmDeleteNode(nodeId) {
    this.showConfirm('确定要删除这个节点吗？正在使用它的隧道将失去出口。', () => {
      this.api('DELETE', '/api/nodes/' + encodeURIComponent(nodeId)).then(() => {
        this.showToast('节点已删除', 'success');
        this.loadNodes();
        this.loadAdminNodes();
        this.loadAdminDonations();
      }).catch(() => {});
    }, '删除节点', true);
  },

  // ================================================================
  //  捐赠节点
  // ================================================================
  _donatePanelAddress() {
    const panelEl = document.getElementById('donatePanel');
    const pubMeta = document.querySelector('meta[name="cloudfrp-public-panel-url"]');
    const publicUrl = ((pubMeta && pubMeta.getAttribute('content')) || '').trim().replace(/\/+$/, '');
    if (panelEl && !panelEl.value) panelEl.value = publicUrl || location.origin;
    return ((panelEl && panelEl.value) || publicUrl || location.origin).trim().replace(/\/+$/, '');
  },

  _donateInstallParams() {
    const panel = this._donatePanelAddress();
    const name = ((document.getElementById('donateName2') || {}).value || '').trim();
    const host = ((document.getElementById('donateHost2') || {}).value || '').trim();
    const speedEl = document.getElementById('donateSpeed2');
    const speed = Math.max(1, Math.min(10000, parseInt((speedEl && speedEl.value) || '10', 10) || 10));
    const ipv6El = document.getElementById('donateIPv6');
    const ipv6 = ((ipv6El && ipv6El.value) || 'auto');
    const region = (((document.getElementById('donateRegion') || {}).value) || '').trim().slice(0, 64);
    const bwEl = document.getElementById('donateBandwidth');
    const bandwidth = Math.max(0, Math.min(1000000, parseInt((bwEl && bwEl.value) || '0', 10) || 0));
    const apEl = document.getElementById('donateAdminPort');
    const adminPort = Math.max(0, Math.min(65535, parseInt((apEl && apEl.value) || '0', 10) || 0));
    const allowedPorts = (((document.getElementById('donateAllowedPorts') || {}).value) || '').trim().slice(0, 256);
    const expiresAt = (((document.getElementById('donateExpiresAt') || {}).value) || '').trim().slice(0, 32);
    const overseasEl = document.getElementById('donateOverseas');
    return {
      panel: panel,
      name: name,
      host: host,
      port: 7000,
      speed: speed,
      ipv6: ipv6,
      region: region,
      bandwidth_mbps: bandwidth,
      admin_port: adminPort,
      allowed_ports: allowedPorts,
      expires_at: expiresAt,
      is_overseas: (overseasEl && overseasEl.checked) ? 1 : 0,
    };
  },

  async _createDonateTicket(kind) {
    const params = this._donateInstallParams();
    try {
      const res = await this.api('POST', '/api/admin/donation-ticket', params);
      const url = kind === 'ps1' ? (res.ps1_url || res.url) : res.url;
      if (!url) { this.showToast('面板未返回安装脚本地址', 'error'); return; }
      this.showToast('限时安装链接已生成（30 分钟内有效）', 'success');
      window.location.href = url;
    } catch (e) { /* api() 已提示 */ }
  },

  downloadDonateScript() { return this._createDonateTicket('sh'); },

  downloadDonateScriptPs1() { return this._createDonateTicket('ps1'); },

  // ================================================================
  //  积分商城
  // ================================================================
  async loadServerPlan() {
    try {
      const d = await this.api('GET', '/api/server-plan');
      const plan = d.plan || {};
      const pts = document.getElementById('serverPlanPoints');
      const spec = document.getElementById('serverPlanSpec');
      const statusEl = document.getElementById('serverPlanStatus');
      const btn = document.getElementById('serverOrderBtn');
      if (pts) pts.textContent = this.fmtNum(plan.points || 0) + ' 积分';
      if (spec) spec.textContent = (plan.spec || plan.name || '') + (plan.duration ? ' · 有效期 ' + plan.duration : '');
      if (statusEl) {
        statusEl.textContent = d.can_purchase
          ? '当前积分 ' + this.fmtNum(d.points || 0) + '，满足兑换条件'
          : (d.message || '请先补充绑定信息');
      }
      if (btn) {
        btn.disabled = !d.can_purchase;
        btn.textContent = d.can_purchase ? '申请兑换' : '条件不足';
      }
      const list = document.getElementById('serverOrderList');
      if (list) {
        const orders = d.orders || [];
        if (!orders.length) {
          list.innerHTML = '<p class="note">还没有服务器兑换记录。</p>';
        } else {
          const label = { pending: '待审批', approved: '已通过', rejected: '已驳回' };
          list.innerHTML = orders.map(o => {
            const cls = o.status === 'approved' ? 'badge-success'
              : o.status === 'rejected' ? 'badge-muted' : 'badge-warning';
            return '<div style="display:flex;align-items:center;gap:10px;padding:8px 0;border-top:1px solid var(--line-soft);">' +
              '<span class="mono" style="flex:1;min-width:0;">#' + this.escapeHtml(o.id) + ' · ' + this.escapeHtml(o.plan_name || '') + (o.duration ? ' · 有效期 ' + this.escapeHtml(o.duration) : '') + '</span>' +
              '<span class="cell-sub">' + this.fmtNum(o.points_cost) + ' 积分</span>' +
              '<span class="badge ' + cls + '">' + (label[o.status] || o.status) + '</span>' +
            '</div>';
          }).join('');
        }
      }
    } catch (e) { /* 忽略 */ }
  },

  async createServerOrder() {
    let info;
    try { info = await this.api('GET', '/api/server-plan'); } catch (e) { return; }
    if (!info.can_purchase) {
      this.showToast(info.message || '请先绑定联系方式', 'warning');
      return;
    }
    const plan = info.plan || {};
    this.showConfirm(
      '确认使用 ' + this.fmtNum(plan.points || 0) + ' 积分兑换「' + (plan.name || '服务器') + '」（有效期 ' + (plan.duration || '1 个月') + '）？提交后需要管理员审批，审批通过后会联系你。',
      async () => {
        try {
          const res = await this.api('POST', '/api/server-orders', {});
          this.showToast(res.message || '申请已提交', 'success');
          this.loadServerPlan();
          this.loadPointsShop();
          this.loadProfile();
          this.loadDashboard();
        } catch (e) { /* 已提示 */ }
      },
      '确认兑换');
  },

  async loadPointsShop() {
    try {
      const pts = await this.api('GET', '/api/user/points');
      document.getElementById('pointsMyPoints').textContent = this.fmtNum(pts.points);
      this._myLevelRaw = pts.membership_level;
      this._myExpiryRaw = pts.membership_expiry;
      const member = this.memberLabel(pts.membership_level);
      document.getElementById('pointsMyMember').textContent = member;
      document.getElementById('pointsExpire').textContent =
        member === '免费' ? '长期' : (pts.membership_expiry ? String(pts.membership_expiry).slice(0, 10) : '永久');
    } catch (e) { /* 忽略 */ }

    try {
      const levels = await this.api('GET', '/api/membership/levels');
      const list = levels.levels ?? levels ?? [];
      this.setMembershipLevels(list);
      const grid = document.getElementById('membershipGrid');
      if (!list.length) {
        grid.innerHTML = '<div class="empty-state"><div class="empty-text">暂无会员等级</div></div>';
        return;
      }
      let myLevel = '';
      try {
        const pts = await this.api('GET', '/api/user/points');
        myLevel = this.memberLabel(pts.membership_level);
      } catch (e) { /* 忽略 */ }
      const isCustomLevel = (l) => /定制/.test(l.level_name || l.name || l.level || '');
      const normalLevels = list.filter(l => !isCustomLevel(l));
      const customLevels = list.filter(isCustomLevel);
      const buildCard = (l) => {
        const name = l.level_name || l.name || l.level || '';
        const need = l.points_required ?? l.required_points ?? 0;
        const label = this.memberLabel(name);
        const isCurrent = label === myLevel;
        const rights = [
          ['积分加成', l.points_bonus != null ? (l.points_bonus || 0) + '%' : null],
          ['隧道上限', l.tunnel_limit != null ? l.tunnel_limit + ' 条' : null],
          ['节点上限', l.node_limit != null ? l.node_limit + ' 个' : null],
          ['自定义域名', l.domain_limit != null ? l.domain_limit + ' 个' : null],
          ['SSL 证书', l.ssl_limit != null ? l.ssl_limit + ' 个' : null],
          ['带宽上限', l.speed_limit != null ? l.speed_limit + ' Mbps' : null],
          ['有效期', !l.duration_days ? '长期' : (l.duration_days >= 36500 ? '永久' : l.duration_days + ' 天')],
        ].filter(r => r[1] !== null);
        const perks = '<ul class="level-perks">' +
          rights.map(r => '<li><span>' + r[0] + '</span><b>' + this.escapeHtml(r[1]) + '</b></li>').join('') + '</ul>';
        const isCustom = /定制/.test(label);
        let action;
        if (isCurrent) action = '<div class="level-note">当前等级</div>';
        else if (isCustom) action = '<a class="btn btn-secondary btn-sm" href="https://qm.qq.com/q/54LdZUL3sQ" target="_blank" rel="noopener">联系客服</a>';
        else if (need > 0) action = '<button class="btn btn-primary btn-sm" data-level-id="' + this.escapeHtml(l.id ?? 0) + '" data-level-name="' + this.escapeHtml(label) + '" data-level-need="' + this.escapeHtml(need) + '">兑换</button>';
        else action = '<div class="level-note">免费档</div>';
        const priceText = isCustom
          ? '联系客服定制'
          : (need > 0 ? this.fmtNum(need) + ' 积分 · ' + (l.duration_days >= 36500 ? '永久' : (l.duration_days ? l.duration_days + ' 天' : '长期')) : '无需积分');
        return '<div class="membership-card' + (isCurrent ? ' current' : '') + '">' +
          '<div class="level-name">' + this.escapeHtml(label) + '</div>' +
          '<div class="level-points">' + priceText + '</div>' +
          perks + action +
        '</div>';
      };
      grid.innerHTML = normalLevels.map(buildCard).join('');
      const group = document.getElementById('customMembershipGroup');
      if (group) {
        group.innerHTML = customLevels.length
          ? '<div class="card"><h3>定制会员组</h3>' +
            '<p class="card-sub">按需定制隧道数量、带宽、节点与专属域名，联系客服获取方案。</p>' +
            '<div class="membership-grid" style="grid-template-columns:repeat(auto-fit,minmax(260px,1fr));">' +
            customLevels.map(buildCard).join('') + '</div></div>'
          : '';
      }
      document.querySelectorAll('[data-level-id]').forEach(btn => {
        btn.addEventListener('click', () => {
          this.exchangeMembership(btn.getAttribute('data-level-id'), btn.getAttribute('data-level-name'), Number(btn.getAttribute('data-level-need')));
        });
      });
    } catch (e) {
      document.getElementById('membershipGrid').innerHTML =
        '<div class="empty-state"><div class="empty-text">加载会员等级失败</div></div>';
    }
  },

  async redeemCode() {
    const input = document.getElementById('redeemCodeInput');
    const code = input.value.trim();
    if (!code) { this.showToast('请输入兑换码', 'warning'); return; }
    try {
      const res = await this.api('POST', '/api/redeem-code', { code: code });
      this.showToast(res.message || '兑换成功', 'success');
      input.value = '';
      this.loadPointsShop();
      this.loadDashboard();
    } catch (e) { /* 已提示 */ }
  },

  exchangeMembership(levelId, level, points) {
    this.showConfirm('确定要使用 ' + this.fmtNum(points) + ' 积分兑换「' + level + '」会员吗？积分扣除后不退回。', async () => {
      try {
        await this.api('POST', '/api/membership/exchange', { level_id: levelId });
        this.showToast('兑换成功！您现在已是「' + level + '」会员', 'success');
        this.loadPointsShop();
        this.loadDashboard();
      } catch (e) { /* 已提示 */ }
    }, '兑换会员');
  },

  // ================================================================
  //  个人中心
  // ================================================================
  async loadProfile() {
    const card = document.getElementById('profileInfoCard');
    try {
      const data = await this.api('GET', '/api/user-info');
      this.userEmail = data.email || '';
      const avatar = data.avatar_url
        ? '<img class="profile-avatar" src="' + this.escapeHtml(data.avatar_url) + '" alt="" onerror="this.style.display=\'none\';this.nextElementSibling.style.display=\'grid\'">' +
          '<span class="profile-avatar profile-avatar--initial" style="display:none">' + this.escapeHtml((data.username || 'U').slice(0, 1).toUpperCase()) + '</span>'
        : '<span class="profile-avatar profile-avatar--initial">' + this.escapeHtml((data.username || 'U').slice(0, 1).toUpperCase()) + '</span>';
      card.innerHTML =
        '<div class="profile-head">' + avatar +
          '<div class="profile-id">' +
            '<div class="profile-name">' + this.escapeHtml(data.username || '-') +
              (data.role === 'admin' ? '<span class="badge badge-info">管理员</span>' : '') + '</div>' +
            '<div class="profile-mail mono">' + this.escapeHtml(data.email || '未绑定邮箱') + '</div>' +
            '<div class="profile-qq">QQ：' + this.escapeHtml(data.qq || '未填写') + '</div>' +
          '</div>' +
        '</div>' +
        '<dl class="profile-stats">' +
          '<div><dt>积分</dt><dd>' + this.fmtNum(data.points) + '</dd></div>' +
          '<div><dt>会员</dt><dd id="profileMembership">' + this.escapeHtml(this.memberLabel(data.membership_level)) + '</dd></div>' +
          '<div><dt>注册时间</dt><dd>' + this.escapeHtml(String(data.created_at || '-').slice(0, 10)) + '</dd></div>' +
          '<div><dt>隧道数</dt><dd>' + this.fmtNum(data.tunnel_count ?? 0) + '</dd></div>' +
        '</dl>';
      this.applyAvatar(data.avatar_url || '');
      this.applyBackground(data.background_url || '');
      this.renderRealname(data);
      document.getElementById('profileToken').textContent = data.token || '未生成';
      const cur = document.getElementById('profileEmailCurrent');
      const badge = document.getElementById('profileEmailBadge');
      if (cur) cur.textContent = data.email || '未绑定';
      if (badge) {
        badge.textContent = data.email ? '已绑定' : '未绑定';
        badge.className = 'badge ' + (data.email ? 'badge-success' : 'badge-warning');
      }
      if (document.getElementById('profileUsername')) document.getElementById('profileUsername').placeholder = data.username || '新用户名';
      if (document.getElementById('profileEmail')) document.getElementById('profileEmail').placeholder = data.email || '输入新邮箱地址';
      if (document.getElementById('profileQQ')) document.getElementById('profileQQ').placeholder = data.qq || 'QQ 号';
      if (document.getElementById('profileWechat')) document.getElementById('profileWechat').placeholder = data.wechat || '微信号';
      if (document.getElementById('profilePhone')) document.getElementById('profilePhone').placeholder = data.phone || '手机号';
    } catch (e) {
      card.innerHTML = '<div class="empty-state"><div class="empty-text">加载个人信息失败</div></div>';
    }
  },

  async updateUsername() {
    const val = document.getElementById('profileUsername').value.trim();
    if (!val) { this.showToast('请输入用户名', 'warning'); return; }
    try {
      const res = await this.api('POST', '/api/update-username', { username: val });
      this.showToast(res.message || '用户名已更新，请重新登录', 'success');
      document.getElementById('profileUsername').value = '';
      // 会话里仍保存旧用户名，重新登录后各项接口才能按新用户名工作
      setTimeout(() => { window.location.href = '/logout'; }, 1200);
    } catch (e) { /* 已提示 */ }
  },

  async updateEmail() {
    const val = document.getElementById('profileEmail').value.trim();
    const pwd = document.getElementById('profileEmailPassword').value;
    if (!val) { this.showToast('请输入邮箱', 'warning'); return; }
    if (!pwd) { this.showToast('请输入当前密码验证身份', 'warning'); return; }
    try {
      await this.api('POST', '/api/update-email', { email: val, current_password: pwd });
      this.showToast('邮箱已更新', 'success');
      document.getElementById('profileEmail').value = '';
      document.getElementById('profileEmailPassword').value = '';
      this.loadProfile();
    } catch (e) { /* 已提示 */ }
  },

  async updateWechat() {
    const el = document.getElementById('profileWechat');
    const val = (el.value || '').trim();
    if (!val) { this.showToast('请输入微信号', 'warning'); return; }
    try {
      await this.api('POST', '/api/update-wechat', { wechat: val });
      this.showToast('微信号已绑定', 'success');
      el.value = '';
      this.loadProfile();
    } catch (e) { /* 已提示 */ }
  },

  async updatePhone() {
    const el = document.getElementById('profilePhone');
    const val = (el.value || '').trim();
    if (!val) { this.showToast('请输入手机号', 'warning'); return; }
    try {
      await this.api('POST', '/api/update-phone', { phone: val });
      this.showToast('手机号已绑定', 'success');
      el.value = '';
      this.loadProfile();
    } catch (e) { /* 已提示 */ }
  },

  async updatePassword() {
    const cur = document.getElementById('profileCurrentPassword').value;
    const next = document.getElementById('profilePassword').value;
    if (!cur) { this.showToast('请输入当前密码', 'warning'); return; }
    if (!next) { this.showToast('请输入新密码', 'warning'); return; }
    if (next.length < 6) { this.showToast('新密码至少 6 位', 'warning'); return; }
    try {
      const res = await this.api('POST', '/api/update-password', { current_password: cur, new_password: next });
      this.showToast(res.message || '密码已更新', 'success');
      document.getElementById('profileCurrentPassword').value = '';
      document.getElementById('profilePassword').value = '';
    } catch (e) { /* 已提示 */ }
  },

  async updateQQ() {
    const val = document.getElementById('profileQQ').value.trim();
    if (!val) { this.showToast('请输入QQ号', 'warning'); return; }
    try {
      await this.api('POST', '/api/update-qq', { qq: val });
      this.showToast('QQ 已更新', 'success');
      document.getElementById('profileQQ').value = '';
      this.loadProfile();
    } catch (e) { /* 已提示 */ }
  },

  renderRealname(data) {
    const box = document.getElementById('realnameBox');
    if (!box) return;
    const status = data.verify_status || 'none';
    const name = this.escapeHtml(data.real_name || '');
    const masked = this.escapeHtml(data.masked_id || '');
    if (status === 'approved') {
      box.innerHTML = '<p><span class="badge badge-success">已实名</span></p>' +
        '<p class="cell-sub" style="margin-top:8px;">' + name + ' · ' + masked + '</p>';
      return;
    }
    if (status === 'pending') {
      box.innerHTML = '<p><span class="badge badge-warning">审核中</span></p>' +
        '<p class="cell-sub" style="margin-top:8px;">' + name + ' · ' + masked + '</p>' +
        '<p class="note">管理员审核通过后即可使用全部功能。</p>';
      return;
    }
    const note = data.verify_note
      ? '<p class="note" style="color:var(--err);">驳回原因：' + this.escapeHtml(data.verify_note) + '</p>'
      : '';
    box.innerHTML = '<p class="card-sub">提交姓名与身份证号后自动核验一致性；未配置核验接口时转人工审核，仅保存脱敏信息。</p>' + note +
      '<div class="input-group"><input class="form-input" id="realnameName" aria-label="真实姓名" placeholder="真实姓名" maxlength="30"></div>' +
      '<div class="input-group" style="margin-top:8px;"><input class="form-input" id="realnameId" aria-label="18 位身份证号" placeholder="18 位身份证号" maxlength="18"></div>' +
      '<button class="btn btn-primary" style="margin-top:10px;" onclick="appState.submitRealname()">提交实名认证</button>';
  },

  async submitRealname() {
    const name = (document.getElementById('realnameName') || {}).value || '';
    const id = (document.getElementById('realnameId') || {}).value || '';
    if (!name.trim() || !id.trim()) { this.showToast('请填写姓名和身份证号', 'warning'); return; }
    try {
      const res = await this.api('POST', '/api/realname/submit', { real_name: name.trim(), id_number: id.trim() });
      this.showToast(res.message || '已提交，等待审核', 'success');
      this.loadProfile();
    } catch (e) { /* 已提示 */ }
  },

  applyBackground(url) {
    const body = document.body;
    if (url) {
      body.style.setProperty('--user-bg', 'url("' + String(url).replace(/"/g, '%22') + '")');
      body.classList.add('has-bg');
    } else {
      body.classList.remove('has-bg');
      body.style.removeProperty('--user-bg');
    }
  },

  async uploadBackground() {
    const input = document.getElementById('backgroundFile');
    const status = document.getElementById('backgroundUploadStatus');
    const file = input && input.files && input.files[0];
    if (!file) { this.showToast('请选择图片文件', 'warning'); return; }
    if (!/^image\/(png|jpeg|webp)$/.test(file.type)) {
      this.showToast('仅支持 PNG / JPG / WebP', 'warning'); return;
    }
    if (file.size > 8 * 1024 * 1024) {
      this.showToast('图片不能超过 8MB', 'warning'); return;
    }
    if (status) status.textContent = '上传中…';
    const fd = new FormData();
    fd.append('background', file);
    try {
      const res = await fetch('/api/background/upload', {
        method: 'POST', body: fd, credentials: 'same-origin',
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.success) throw new Error(data.message || '上传失败');
      if (status) status.textContent = '已应用';
      input.value = '';
      const name = document.getElementById('backgroundFileName');
      if (name) name.textContent = '未选择文件';
      this.applyBackground(data.background_url);
      this.showToast('背景图已更新', 'success');
    } catch (e) {
      if (status) status.textContent = (e && e.message) || '上传失败';
      this.showToast((e && e.message) || '上传失败', 'error');
    }
  },

  async removeBackground() {
    try {
      await this.api('POST', '/api/background/remove', {});
      this.applyBackground('');
      const status = document.getElementById('backgroundUploadStatus');
      if (status) status.textContent = '背景已移除';
      this.showToast('背景已移除', 'success');
    } catch (e) { /* 已提示 */ }
  },

  applyAvatar(url) {
    document.querySelectorAll('.user-avatar').forEach(el => {
      if (url) {
        el.innerHTML = '<img src="' + this.escapeHtml(url) + '" alt="">';
      }
    });
  },

  async uploadAvatar() {
    const input = document.getElementById('avatarFile');
    const status = document.getElementById('avatarUploadStatus');
    const file = input && input.files && input.files[0];
    if (!file) { this.showToast('请选择图片文件', 'warning'); return; }
    if (!/^image\/(png|jpeg|webp)$/.test(file.type)) {
      this.showToast('仅支持 PNG / JPG / WebP', 'warning');
      return;
    }
    if (file.size > 3 * 1024 * 1024) {
      this.showToast('图片不能超过 3MB', 'warning');
      return;
    }
    if (status) status.textContent = '上传中…';
    const fd = new FormData();
    fd.append('avatar', file);
    try {
      const res = await fetch('/api/avatar/upload', {
        method: 'POST', body: fd, credentials: 'same-origin',
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.success) throw new Error(data.message || '上传失败');
      if (status) status.textContent = '上传成功';
      this.showToast('头像已更新', 'success');
      input.value = '';
      this.applyAvatar(data.avatar_url);
      this.loadProfile();
    } catch (e) {
      if (status) status.textContent = (e && e.message) || '上传失败';
      this.showToast((e && e.message) || '上传失败', 'error');
    }
  },

  copyToken() {
    const token = document.getElementById('profileToken').textContent;
    if (token && token !== '-' && token !== '未生成') this.copyText(token);
  },

  // ===== 邮箱验证码（6 格 OTP） =====
  maskEmail(e) {
    if (!e || e.indexOf('@') < 0) return e || '你的邮箱';
    const parts = e.split('@');
    return parts[0].slice(0, Math.min(3, parts[0].length)) + '****@' + parts[1];
  },

  buildOtpBoxes() {
    const wrap = document.getElementById('otpBoxes');
    wrap.innerHTML = '';
    for (let i = 0; i < 6; i++) {
      const inp = document.createElement('input');
      inp.className = 'otp-box';
      inp.type = 'text';
      inp.inputMode = 'numeric';
      inp.autocomplete = 'one-time-code';
      inp.maxLength = 1;
      inp.setAttribute('aria-label', '验证码第 ' + (i + 1) + ' 位');
      inp.addEventListener('input', () => {
        inp.value = inp.value.replace(/\D/g, '').slice(0, 1);
        this.clearOtpError();
        if (inp.value && i < 5) wrap.children[i + 1].focus();
      });
      inp.addEventListener('keydown', (ev) => {
        if (ev.key === 'Backspace' && !inp.value && i > 0) wrap.children[i - 1].focus();
        if (ev.key === 'ArrowLeft' && i > 0) wrap.children[i - 1].focus();
        if (ev.key === 'ArrowRight' && i < 5) wrap.children[i + 1].focus();
        if (ev.key === 'Enter') this.otpSubmit();
      });
      inp.addEventListener('paste', (ev) => {
        ev.preventDefault();
        const digits = (ev.clipboardData.getData('text') || '').replace(/\D/g, '').slice(0, 6);
        const list = digits.split('');
        list.forEach((d, k) => { if (wrap.children[i + k]) wrap.children[i + k].value = d; });
        const next = Math.min(i + list.length, 5);
        wrap.children[next].focus();
        this.clearOtpError();
      });
      wrap.appendChild(inp);
    }
  },

  otpValue() {
    return [...document.querySelectorAll('#otpBoxes .otp-box')].map(x => x.value).join('');
  },

  clearOtpError() {
    const err = document.getElementById('otpError');
    if (err) err.textContent = '';
    document.querySelectorAll('#otpBoxes .otp-box').forEach(b => b.classList.remove('is-error'));
  },

  showOtpError(msg) {
    const err = document.getElementById('otpError');
    if (err) err.textContent = msg || '';
    document.querySelectorAll('#otpBoxes .otp-box').forEach(b => b.classList.add('is-error'));
    const first = document.querySelector('#otpBoxes .otp-box');
    if (first) first.focus();
  },

  openOtpModal(purpose, title, email, run) {
    this._otpPurpose = purpose;
    this._otpRun = run;
    this.buildOtpBoxes();
    this.clearOtpError();
    document.getElementById('otpTitle').textContent = (title || '高风险操作') + ' · 邮箱验证';
    document.getElementById('otpSub').innerHTML =
      '验证码已发送至 <b>' + this.escapeHtml(this.maskEmail(email)) + '</b>，10 分钟内有效';
    const btn = document.getElementById('otpSubmitBtn');
    btn.disabled = false;
    btn.textContent = '验证';
    this.openOverlay('otpModal', '.otp-box');
    this.otpCountdown(60);
  },

  closeOtp() {
    this.closeOverlay('otpModal');
    if (this._otpTimer) { clearInterval(this._otpTimer); this._otpTimer = null; }
    this._otpRun = null;
  },

  otpCountdown(sec) {
    const b = document.getElementById('otpResendBtn');
    if (!b) return;
    if (this._otpTimer) clearInterval(this._otpTimer);
    let left = sec;
    b.disabled = true;
    b.textContent = left + ' 秒后可重发';
    this._otpTimer = setInterval(() => {
      left -= 1;
      if (left <= 0) {
        clearInterval(this._otpTimer);
        this._otpTimer = null;
        b.disabled = false;
        b.textContent = '重新发送';
      } else {
        b.textContent = left + ' 秒后可重发';
      }
    }, 1000);
  },

  async otpResend() {
    const b = document.getElementById('otpResendBtn');
    if (b && b.disabled) return;
    const captchaId = await this.withCaptcha();
    if (!captchaId) return;
    try {
      const sent = await this.api('POST', '/api/email/send-code', { purpose: this._otpPurpose, captcha_id: captchaId });
      this.showToast(sent.message || '验证码已重新发送', 'success');
      this.otpCountdown(60);
    } catch (e) { /* 已提示 */ }
  },

  async otpSubmit() {
    const code = this.otpValue();
    if (code.length !== 6) { this.showOtpError('请输入完整的 6 位验证码'); return; }
    const btn = document.getElementById('otpSubmitBtn');
    btn.disabled = true;
    btn.textContent = '验证中…';
    try {
      await this._otpRun(code);
      this.closeOtp();
    } catch (e) {
      this.showOtpError((e && e.message) || '验证失败，请重试');
      btn.disabled = false;
      btn.textContent = '验证';
    }
  },

  guardHighRisk(purpose, confirmText, run, title) {
    this.showConfirm(confirmText, async () => {
      const captchaId = await this.withCaptcha();
      if (!captchaId) return;
      let sent;
      try {
        sent = await this.api('POST', '/api/email/send-code', { purpose: purpose, captcha_id: captchaId });
      } catch (e) { return; }
      if (sent && sent.configured === false) {
        this.showToast('邮箱服务未配置，请联系管理员', 'warning');
        return;
      }
      this.openOtpModal(purpose, title, this.userEmail || '', run);
    }, '继续');
  },

  async regenerateToken() {
    this.guardHighRisk('regenerate_token', '确定要重新生成 Token 吗？旧 Token 将立即失效，使用旧 Token 的 frpc 会被断开。', async (code) => {
      const res = await this.api('POST', '/api/regenerate-token', { email_code: code });
      document.getElementById('profileToken').textContent = res.token || '已重新生成';
      this.showToast('Token 已重新生成', 'success');
    }, '重新生成 Token');
  },

  async deleteAccount() {
    this.guardHighRisk('delete_account', '确定要注销账户吗？所有隧道与积分将被永久删除，此操作不可恢复！', async (code) => {
      await this.api('POST', '/api/delete-account', { email_code: code });
      this.showToast('账户已注销', 'success');
      setTimeout(() => { window.location.href = '/logout'; }, 1200);
    }, '注销账户');
  },

  async stopAllTunnels() {
    this.guardHighRisk('stop_all_tunnels', '确定要停止所有隧道吗？所有使用这些隧道的 frpc 都会断开。', async (code) => {
      await this.api('POST', '/api/stop-all-tunnels', { email_code: code });
      this.showToast('已停止所有隧道', 'success');
      this.loadDashboard();
      this.loadTunnels();
    }, '停止所有隧道');
  },

  // ================================================================
  //  管理员后台
  // ================================================================
  switchAdminTab(tabId) {
    this.currentAdminTab = tabId;
    document.querySelectorAll('#adminTabs .tab-item').forEach(t => {
      const on = t.dataset.tab === tabId;
      t.classList.toggle('active', on);
      t.setAttribute('aria-selected', on ? 'true' : 'false');
      t.tabIndex = on ? 0 : -1;
    });
    document.querySelectorAll('.tab-content[id^="tab-admin"]').forEach(t =>
      t.classList.toggle('active', t.id === 'tab-' + tabId));
    switch (tabId) {
      case 'admin-users': this.loadAdminUsers(); break;
      case 'admin-tunnels': break;
      case 'admin-nodes': this.loadAdminNodes(); break;
      case 'admin-donations': this.loadAdminDonations(); break;
      case 'admin-server-orders': this.loadAdminServerOrders(); break;
      case 'admin-ads': this.loadAdminAds(); break;
      case 'admin-traffic-flags': this.loadTrafficFlags(); break;
      case 'admin-certs': this.loadAdminCerts(); break;
      case 'admin-codes': this.loadAdminCodes(); break;
      case 'admin-frps': this.loadTraffic(); this.loadAdminFRPS(); break;
      case 'admin-backup': this.loadAdminBackups(); break;
    }
  },

  async loadAdminBackups() {
    const el = document.getElementById('backupList');
    if (!el) return;
    try {
      const d = await this.api('GET', '/api/admin/backup/list');
      const items = d.backups || [];
      if (!items.length) {
        el.innerHTML = '<p class="note">还没有快照，点上方「下载当前备份」会立即生成一份。</p>';
        return;
      }
      el.innerHTML = items.map(b => {
        const size = b.size >= 1048576 ? (b.size / 1048576).toFixed(1) + ' MB'
          : (b.size / 1024).toFixed(0) + ' KB';
        const when = new Date(b.mtime * 1000).toLocaleString();
        return '<div style="display:flex;align-items:center;gap:12px;padding:9px 0;border-top:1px solid var(--line-soft);">' +
          '<span class="mono" style="flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">' + this.escapeHtml(b.name) + '</span>' +
          '<span class="cell-sub">' + this.escapeHtml(size) + '</span>' +
          '<span class="cell-sub">' + this.escapeHtml(when) + '</span>' +
          '<a class="btn btn-ghost btn-sm" href="/api/admin/backup/file/' + encodeURIComponent(b.name) + '">下载</a>' +
        '</div>';
      }).join('');
    } catch (e) {
      el.innerHTML = '<p class="note">快照列表加载失败</p>';
    }
  },

  restoreBackup() {
    const input = document.getElementById('restoreBackupFile');
    const status = document.getElementById('backupStatus');
    const file = input && input.files && input.files[0];
    if (!file) { this.showToast('请先选择 .db 备份文件', 'warning'); return; }
    this.showConfirm('恢复会覆盖当前所有用户、隧道、节点和积分数据。面板会自动先保存一份当前库，确定继续吗？', async () => {
      if (status) status.textContent = '恢复中…';
      const fd = new FormData();
      fd.append('backup', file);
      try {
        const res = await fetch('/api/admin/backup/restore', {
          method: 'POST', body: fd, credentials: 'same-origin',
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok || !data.success) throw new Error(data.message || '恢复失败');
        if (status) status.textContent = data.message || '恢复完成';
        this.showToast('恢复完成，页面即将刷新', 'success');
        setTimeout(() => location.reload(), 1500);
      } catch (e) {
        if (status) status.textContent = (e && e.message) || '恢复失败';
        this.showToast((e && e.message) || '恢复失败', 'error');
      }
    }, '确认恢复');
  },

  // —— 用户管理 ——
  async loadAdminUsers() {
    const tbody = document.getElementById('adminUserTableBody');
    try {
      const search = ((document.getElementById('adminUserSearch') || {}).value || '').trim().toLowerCase();
      // 后端 /api/admin/users 暂不支持 search 参数，这里在前端过滤（用户名/邮箱/ID）
      const data = await this.api('GET', '/api/admin/users');
      const all = data.users ?? data ?? [];
      const users = search
        ? all.filter(u => String(u.username || '').toLowerCase().indexOf(search) !== -1
            || String(u.email || '').toLowerCase().indexOf(search) !== -1
            || String(u.id) === search)
        : all;
      this.adminUsersData = users;
      if (!users.length) {
        tbody.innerHTML = '<tr><td colspan="8"><div class="empty-state"><div class="empty-text">' +
          (search ? '没有匹配的用户' : '暂无用户') + '</div></div></td></tr>';
        return;
      }
      tbody.innerHTML = users.map(u => {
        return '<tr>' +
          '<td class="mono">' + (u.id ?? '-') + '</td>' +
          '<td><div class="cell-main">' + this.escapeHtml(u.username || '-') + '</div></td>' +
          '<td class="mono cell-sub">' + this.escapeHtml(u.email || '未绑定') + '</td>' +
          '<td>' + this.fmtNum(u.points) + '</td>' +
          '<td>' + this.escapeHtml(this.memberLabel(u.membership_level ?? u.membership ?? u.level)) +
            '<div class="cell-sub">限速 ' + (u.effective_speed > 0 ? u.effective_speed + ' MB/s' : '跟随会员') +
            (u.bandwidth_limit > 0 ? ' · 管理员设定' : '') +
            (u.effective_limits ? ' · 隧道 ' + (u.effective_limits.tunnel || 0) + ' 条' : '') + '</div></td>' +
          '<td>' + (function (st, nm, l4, uid) {
            if (st === 'approved') return '<span class="badge badge-success">已实名</span><div class="cell-sub">' + nm + ' · ' + l4 + '</div>';
            if (st === 'pending') return '<span class="badge badge-warning">审核中</span><div class="cell-sub">' + nm + ' · ' + l4 +
              '</div><div class="btn-group" style="margin-top:4px;"><button class="btn btn-success btn-xs" data-realname-ok="' + uid + '">通过</button>' +
              '<button class="btn btn-warning btn-xs" data-realname-no="' + uid + '">驳回</button></div>';
            return '<span class="badge badge-muted">未认证</span>';
          })(u.verify_status || 'none', this.escapeHtml(u.real_name || '-'), this.escapeHtml(u.id_last4 || ''), u.id) + '</td>' +
          '<td class="mono cell-sub">' + this.escapeHtml(String(u.created_at ?? '-').slice(0, 10)) + '</td>' +
          '<td><div class="btn-group">' +
            '<button class="btn btn-ghost btn-xs" data-uid-tunnels="' + u.id + '">隧道</button>' +
            '<button class="btn btn-ghost btn-xs" data-uid-custom="' + u.id + '">定制</button>' +
            '<button class="btn btn-ghost btn-xs" data-uid-bandwidth="' + u.id + '">限速</button>' +
            '<button class="btn btn-ghost btn-xs" data-uid-password="' + u.id + '">重置密码</button>' +
            '<button class="btn btn-danger btn-xs" data-uid-delete="' + u.id + '">删除</button>' +
          '</div></td>' +
        '</tr>';
      }).join('');
      tbody.querySelectorAll('[data-uid-tunnels]').forEach(b =>
        b.addEventListener('click', () => this.adminUserTunnels(b.getAttribute('data-uid-tunnels'))));
      tbody.querySelectorAll('[data-uid-custom]').forEach(b =>
        b.addEventListener('click', () => this.adminCustomizeUser(b.getAttribute('data-uid-custom'))));
      tbody.querySelectorAll('[data-uid-bandwidth]').forEach(b =>
        b.addEventListener('click', () => this.adminSetBandwidth(b.getAttribute('data-uid-bandwidth'))));
      tbody.querySelectorAll('[data-uid-password]').forEach(b =>
        b.addEventListener('click', () => this.adminResetPassword(b.getAttribute('data-uid-password'))));
      tbody.querySelectorAll('[data-realname-ok]').forEach(b =>
        b.addEventListener('click', () => this.adminReviewRealname(b.getAttribute('data-realname-ok'), 'approved')));
      tbody.querySelectorAll('[data-realname-no]').forEach(b =>
        b.addEventListener('click', () => this.adminReviewRealname(b.getAttribute('data-realname-no'), 'rejected')));
      tbody.querySelectorAll('[data-uid-delete]').forEach(b =>
        b.addEventListener('click', () => this.adminDeleteUser(b.getAttribute('data-uid-delete'))));
    } catch (e) {
      tbody.innerHTML = '<tr><td colspan="8"><div class="empty-state"><div class="empty-text">加载失败</div></div></td></tr>';
    }
  },

  adminReviewRealname(id, status) {
    const label = status === 'approved' ? '通过' : '驳回';
    this.showConfirm('确定' + label + '用户 #' + id + ' 的实名认证吗？', () => {
      this.api('PUT', '/api/admin/users/' + id + '/realname', { status: status, note: '' })
        .then(res => {
          this.showToast(res.message || ('已' + label), 'success');
          this.loadAdminUsers();
        }).catch(() => {});
    }, label);
  },

  adminDeleteUser(id) {
    this.showConfirm('确定要删除用户 #' + id + ' 吗？该用户的所有隧道与积分都会被删除。', () => {
      this.api('DELETE', '/api/admin/users/' + id).then(() => {
        this.showToast('用户已删除', 'success');
        this.loadAdminUsers();
      }).catch(() => {});
    }, '删除用户', true);
  },

  async adminCustomizeUser(id) {
    const user = (this.adminUsersData || []).find(u => String(u.id) === String(id)) || {};
    let levels = [];
    try {
      const data = await this.api('GET', '/api/membership/levels');
      levels = (data.levels ?? data ?? []).map(l => ({
        value: String(l.id),
        label: this.memberLabel(l.level_name || l.name || ''),
      }));
    } catch (e) { /* 等级加载失败时仍可改额度 */ }
    const levelOptions = [{ value: '', label: '不修改会员等级' }].concat(levels);
    this.showForm('定制会员 · 用户 #' + id, [
      { name: 'level_id', label: '会员等级', type: 'select', options: levelOptions },
      { name: 'days', label: '有效期', type: 'select', value: '365', options: [
        { value: '30', label: '30 天' }, { value: '90', label: '90 天' },
        { value: '365', label: '365 天' }, { value: '99999', label: '永久' },
      ] },
      { name: 'tunnel', label: '隧道上限（0 = 跟随等级）', type: 'number', value: user.custom_tunnel_limit || 0 },
      { name: 'node', label: '节点上限（0 = 跟随等级）', type: 'number', value: user.custom_node_limit || 0 },
      { name: 'domain', label: '域名上限（0 = 跟随等级）', type: 'number', value: user.custom_domain_limit || 0 },
      { name: 'ssl', label: 'SSL 上限（0 = 跟随等级）', type: 'number', value: user.custom_ssl_limit || 0 },
      { name: 'bandwidth', label: '带宽限速 MB/s（0 = 跟随等级）', type: 'number', value: user.bandwidth_limit || 0 },
    ], async (data) => {
      const tasks = [];
      if (data.level_id) {
        tasks.push(this.api('PUT', '/api/admin/users/' + id + '/membership', {
          level_id: parseInt(data.level_id, 10),
          days: parseInt(data.days, 10) || 365,
        }));
      }
      tasks.push(this.api('PUT', '/api/admin/users/' + id + '/limits', {
        tunnel: parseInt(data.tunnel, 10) || 0,
        node: parseInt(data.node, 10) || 0,
        domain: parseInt(data.domain, 10) || 0,
        ssl: parseInt(data.ssl, 10) || 0,
      }));
      tasks.push(this.api('PUT', '/api/admin/users/' + id + '/bandwidth', {
        limit: parseInt(data.bandwidth, 10) || 0,
      }));
      await Promise.all(tasks);
      this.showToast('定制会员已更新', 'success');
      this.loadAdminUsers();
    });
  },

  adminSetBandwidth(id) {
    const user = (this.adminUsersData || []).find(u => String(u.id) === String(id)) || {};
    this.showForm('设置限速 · 用户 #' + id, [
      { name: 'limit', label: '限速 MB/s（0 = 跟随会员等级）', type: 'number', value: user.bandwidth_limit || 0 },
    ], async (data) => {
      await this.api('PUT', '/api/admin/users/' + id + '/bandwidth', {
        limit: parseInt(data.limit, 10) || 0,
      });
      this.showToast('限速已更新', 'success');
      this.loadAdminUsers();
    });
  },

  adminResetPassword(id) {
    this.showForm('重置密码 · 用户 #' + id, [
      { name: 'password', label: '新密码', type: 'password', placeholder: '输入新密码', required: true },
    ], async (data) => {
      try {
        await this.api('PUT', '/api/admin/users/' + id + '/password', { password: data.password });
        this.showToast('密码已重置', 'success');
      } catch (e) { throw e; }
    });
  },

  adminUserTunnels(id) {
    this.switchAdminTab('admin-tunnels');
    document.getElementById('adminTunnelSearch').value = id;
    this.loadAdminTunnels(id);
  },

  // —— 隧道管理 ——
  async loadAdminTunnels(userId) {
    let uid = userId ?? ((document.getElementById('adminTunnelSearch') || {}).value);
    const tbody = document.getElementById('adminTunnelTableBody');
    uid = String(uid || '').trim();
    if (!uid) { this.showToast('请输入用户 ID', 'warning'); return; }
    try {
      const data = await this.api('GET', '/api/admin/users/' + encodeURIComponent(uid) + '/tunnels');
      const tunnels = data.tunnels ?? data ?? [];
      if (!tunnels.length) {
        tbody.innerHTML = '<tr><td colspan="7"><div class="empty-state"><div class="empty-text">该用户暂无隧道</div></div></td></tr>';
        return;
      }
      tbody.innerHTML = tunnels.map(t => {
        const online = t.status === 'online' || t.status === 'running';
        return '<tr>' +
          '<td class="mono">' + (t.id ?? '-') + '</td>' +
          '<td><div class="cell-main">' + this.escapeHtml(t.name || '-') + '</div>' +
            '<div class="cell-sub">' +
              (t.custom_domain ? this.escapeHtml(t.custom_domain) : '') +
              (t.proxy_protocol ? (t.custom_domain ? ' · ' : '') + 'Proxy Protocol ' + this.escapeHtml(String(t.proxy_protocol).toUpperCase()) : '') +
              (t.backup_node_id ? ((t.custom_domain || t.proxy_protocol) ? ' · ' : '') + '备用 ' + this.escapeHtml(t.backup_node_name || t.backup_node_id) : '') +
            '</div></td>' +
          '<td class="mono">' + (t.user_id ?? uid) + '</td>' +
          '<td><span class="type-tag">' + this.escapeHtml((t.type || '-').toUpperCase()) + '</span></td>' +
          '<td><span class="mono">' + this.escapeHtml((t.local_ip || '127.0.0.1') + ':' + (t.local_port ?? '')) + '</span></td>' +
          '<td class="mono">' + (t.remote_port ?? '-') + '</td>' +
          '<td>' + (online
            ? '<span class="badge badge-success"><span class="dot dot-success"></span>在线</span>'
            : '<span class="badge badge-muted"><span class="dot dot-muted"></span>离线</span>') + '</td>' +
        '</tr>';
      }).join('');
    } catch (e) {
      tbody.innerHTML = '<tr><td colspan="7"><div class="empty-state"><div class="empty-text">加载失败</div></div></td></tr>';
    }
  },

  // —— 节点管理 ——
  async loadAdminServerOrders() {
    const tbody = document.getElementById('adminServerOrderBody');
    if (!tbody) return;
    try {
      const d = await this.api('GET', '/api/admin/server-orders');
      const st = d.stats || {};
      const set = (id, v) => { const el = document.getElementById(id); if (el) el.textContent = this.fmtNum(v); };
      set('serverOrderPending', st.pending || 0);
      set('serverOrderApproved', st.approved || 0);
      set('serverOrderRejected', st.rejected || 0);
      const orders = d.orders || [];
      if (!orders.length) {
        tbody.innerHTML = '<tr><td colspan="8"><div class="empty-state"><div class="empty-text">暂无服务器订单</div></div></td></tr>';
        return;
      }
      const labels = { pending: ['待审批', 'badge-warning'], approved: ['已通过', 'badge-success'], rejected: ['已驳回', 'badge-muted'] };
      tbody.innerHTML = orders.map(o => {
        const info = labels[o.status] || [o.status, 'badge-muted'];
        return '<tr>' +
          '<td class="mono">#' + this.escapeHtml(o.id) + '</td>' +
          '<td><div class="cell-main">' + this.escapeHtml(o.username || ('用户#' + o.user_id)) + '</div>' +
            '<div class="cell-sub">' + this.escapeHtml(o.email || '') + '</div></td>' +
          '<td class="cell-sub" style="max-width:240px;white-space:normal;">' + this.escapeHtml(o.contact || '-') + '</td>' +
          '<td>' + this.escapeHtml(o.plan_name || '-') + '<div class="cell-sub">' + this.escapeHtml(o.spec || '') + '</div>' + (o.duration ? '<div class="cell-sub">有效期 ' + this.escapeHtml(o.duration) + '</div>' : '') + '</td>' +
          '<td class="mono">' + this.fmtNum(o.points_cost) + '</td>' +
          '<td><span class="badge ' + info[1] + '">' + info[0] + '</span></td>' +
          '<td class="mono cell-sub">' + this.escapeHtml(String(o.created_at || '-').slice(0, 16)) + '</td>' +
          '<td><div class="btn-group">' +
            (o.status === 'pending'
              ? '<button class="btn btn-success btn-xs" data-server-ok="' + o.id + '">通过</button>' +
                '<button class="btn btn-warning btn-xs" data-server-no="' + o.id + '">驳回</button>'
              : '<span class="cell-sub">' + this.escapeHtml(o.note || '已处理') + '</span>') +
          '</div></td>' +
        '</tr>';
      }).join('');
      tbody.querySelectorAll('[data-server-ok]').forEach(b =>
        b.addEventListener('click', () => this.reviewServerOrder(b.getAttribute('data-server-ok'), 'approved')));
      tbody.querySelectorAll('[data-server-no]').forEach(b =>
        b.addEventListener('click', () => this.reviewServerOrder(b.getAttribute('data-server-no'), 'rejected')));
    } catch (e) {
      tbody.innerHTML = '<tr><td colspan="8"><div class="empty-state"><div class="empty-text">加载失败</div></div></td></tr>';
    }
  },

  reviewServerOrder(id, status) {
    const label = status === 'approved' ? '通过' : '驳回（自动退回积分）';
    this.showForm('审核服务器订单 #' + id, [
      { name: 'note', label: '备注 / 联系情况（可选）', placeholder: status === 'approved' ? '例：已加 QQ 联系，安排开通' : '例：信息不完整' },
    ], async (data) => {
      try {
        const res = await this.api('PUT', '/api/admin/server-orders/' + id, { status: status, note: data.note || '' });
        this.showToast(res.message || ('已' + label), 'success');
        this.loadAdminServerOrders();
      } catch (e) { throw e; }
    });
  },

  async loadAdminDonations() {
    const tbody = document.getElementById('adminDonationTableBody');
    if (!tbody) return;
    try {
      const data = await this.api('GET', '/api/admin/donations');
      const search = ((document.getElementById('adminDonationSearch') || {}).value || '').trim().toLowerCase();
      const list = (data.donations || []).filter(n =>
        !search || String(n.name || '').toLowerCase().includes(search)
        || String(n.donated_by || '').toLowerCase().includes(search)
        || String(n.region || '').toLowerCase().includes(search));
      document.getElementById('donationStatTotal').textContent = data.total ?? 0;
      document.getElementById('donationStatPending').textContent = data.pending ?? 0;
      document.getElementById('donationStatOnline').textContent = data.online ?? 0;
      if (!list.length) {
        tbody.innerHTML = '<tr><td colspan="9"><div class="empty-state"><div class="empty-text">' +
          (search ? '没有匹配的捐赠节点' : '暂无捐赠节点') + '</div></div></td></tr>';
        return;
      }
      tbody.innerHTML = list.map(n => {
        const audit = n.audit_status || (Number(n.approved) === 1 ? 'approved' : 'pending');
        const approved = audit === 'approved';
        const online = (n.status === 'online' || n.status === 'active') && approved;
        const addr = n.host ? (n.host + (n.port ? ':' + n.port : '')) : '-';
        const auditBadge = audit === 'approved'
          ? '<span class="badge badge-success">已通过</span>'
          : audit === 'rejected'
            ? '<span class="badge badge-error">已驳回</span>'
            : '<span class="badge badge-warning">待审核</span>';
        const statusBadge = online
          ? '<span class="badge badge-success">在线</span>'
          : '<span class="badge badge-muted">离线</span>';
        const auditButtons =
          (approved ? '' : '<button class="btn btn-success btn-xs" data-donation-approve="' + this.escapeHtml(n.node_id) + '">通过</button>') +
          (audit === 'rejected' ? '' : '<button class="btn btn-warning btn-xs" data-donation-reject="' + this.escapeHtml(n.node_id) + '">' + (approved ? '撤销审核' : '驳回') + '</button>');
        const region = String(n.region || '').trim();
        const regionCell = '<div class="cell-main">' + this.escapeHtml(region || '-') + '</div>' +
          (Number(n.is_overseas) === 1 ? '<span class="badge badge-info">海外</span>' : '');
        const bwCell = '<div>' + (n.bandwidth_mbps ? this.escapeHtml(String(n.bandwidth_mbps)) + ' Mbps' : '-') + '</div>' +
          '<div class="cell-sub">管理端口 ' + this.escapeHtml(n.admin_port ? String(n.admin_port) : '自动') + '</div>';
        const loadCell = '<div>' + this.escapeHtml(this._nodeLatencyText(n)) + '</div>' +
          '<div class="cell-sub">CPU ' + this._nodeCpu(n).toFixed(0) + '% · 内存 ' + this._nodeMem(n).toFixed(0) + '%</div>';
        const expiresText = n.expires_at
          ? String(n.expires_at).slice(0, 10) + (this._nodeExpired(n) ? '（已过期）' : '')
          : '长期';
        return '<tr>' +
          '<td><div class="cell-main">' + this.escapeHtml(n.name || n.node_id) + '</div>' +
            '<div class="cell-sub mono">' + this.escapeHtml(n.node_id) + '</div>' +
            '<div class="cell-sub">创建 ' + this.escapeHtml(String(n.created_at || '-').slice(0, 10)) + '</div></td>' +
          '<td>' + regionCell + '</td>' +
          '<td>' + bwCell + '</td>' +
          '<td>' + loadCell + '</td>' +
          '<td class="mono cell-sub">' + this.escapeHtml(expiresText) + '</td>' +
          '<td class="mono cell-sub">' + this.escapeHtml(addr) + '</td>' +
          '<td><div>' + statusBadge + '</div><div style="margin-top:4px;">' + auditBadge + '</div></td>' +
          '<td>' + this.escapeHtml(n.donated_by || '-') + '</td>' +
          '<td><div class="btn-group">' +
            auditButtons +
            '<button class="btn btn-ghost btn-xs" data-donation-edit="' + this.escapeHtml(n.node_id) + '">编辑</button>' +
            '<button class="btn btn-danger btn-xs" data-donation-delete="' + this.escapeHtml(n.node_id) + '">删除</button>' +
          '</div></td>' +
        '</tr>';
      }).join('');
      tbody.querySelectorAll('[data-donation-approve]').forEach(b =>
        b.addEventListener('click', () => this.approveNode(b.getAttribute('data-donation-approve'), true)));
      tbody.querySelectorAll('[data-donation-reject]').forEach(b =>
        b.addEventListener('click', () => this.approveNode(b.getAttribute('data-donation-reject'), false)));
      tbody.querySelectorAll('[data-donation-edit]').forEach(b =>
        b.addEventListener('click', () => this.adminEditNodeMeta(b.getAttribute('data-donation-edit'))));
      tbody.querySelectorAll('[data-donation-delete]').forEach(b =>
        b.addEventListener('click', () => this.confirmDeleteNode(b.getAttribute('data-donation-delete'))));
    } catch (e) {
      tbody.innerHTML = '<tr><td colspan="9"><div class="empty-state"><div class="empty-text">加载失败</div></div></td></tr>';
    }
  },

  async loadAdminNodes() {
    const grid = document.getElementById('adminNodeGrid');
    try {
      const data = await this.api('GET', '/api/nodes');
      const nodes = data.nodes ?? data ?? [];
      this.adminNodesData = nodes;
      if (!nodes.length) {
        grid.innerHTML = '<div class="empty-state empty-card"><div class="empty-text">暂无节点</div><div class="empty-sub">捐赠节点接入后会出现在这里，等待审核</div></div>';
        return;
      }
      await this._patchNodeCards(grid, nodes, (n) => {
        const audit = n.audit_status || (Number(n.approved) === 1 ? 'approved' : 'pending');
        const approved = audit === 'approved';
        const isOnline = n.status === 'online' || n.status === 'active';
        const badge = audit === 'pending'
          ? '<span class="badge badge-warning">待审核</span>'
          : audit === 'rejected'
            ? '<span class="badge badge-error">已驳回</span>'
            : (isOnline
              ? '<span class="badge badge-success"><span class="dot dot-success"></span>在线</span>'
              : '<span class="badge badge-muted"><span class="dot dot-muted"></span>离线</span>');
        const s = n.stats || {};
        const meta = [
          ['今日上传', this.fmtBytes(s.daily_upload ?? 0)],
          ['今日下载', this.fmtBytes(s.daily_download ?? 0)],
          ['客户端数', this.fmtNum(s.client_count ?? 0)],
          ['地区', (n.region || '-') + (Number(n.is_overseas) === 1 ? ' · 海外' : '')],
          ['带宽', n.bandwidth_mbps ? n.bandwidth_mbps + ' Mbps' : '-'],
          ['管理端口', n.admin_port ? String(n.admin_port) : '自动'],
          ['延迟', this._nodeLatencyText(n)],
          ['CPU占用', this._nodeCpu(n).toFixed(2) + '%'],
          ['内存占用', this._nodeMem(n).toFixed(2) + '%'],
          ['允许端口', n.allowed_ports || '不限'],
          ['有效期', n.expires_at ? (String(n.expires_at).slice(0, 10) + (this._nodeExpired(n) ? '（已过期）' : '')) : '长期'],
          ['心跳', n.heartbeat_age != null ? this.fmtAgo(n.heartbeat_age) : '-'],
        ];
        let actions;
        if (audit === 'pending') {
          actions = '<button class="btn btn-ghost btn-sm" data-an-meta="' + this.escapeHtml(n.node_id) + '">编辑</button>' +
            '<button class="btn btn-success btn-sm" data-an-approve="' + this.escapeHtml(n.node_id) + '">通过</button>' +
            '<button class="btn btn-warning btn-sm" data-an-reject="' + this.escapeHtml(n.node_id) + '">拒绝</button>' +
            '<button class="btn btn-danger btn-sm" data-an-delete="' + this.escapeHtml(n.node_id) + '">删除</button>';
        } else if (audit === 'rejected') {
          actions = '<button class="btn btn-ghost btn-sm" data-an-meta="' + this.escapeHtml(n.node_id) + '">编辑</button>' +
            '<button class="btn btn-success btn-sm" data-an-approve="' + this.escapeHtml(n.node_id) + '">通过</button>' +
            '<button class="btn btn-danger btn-sm" data-an-delete="' + this.escapeHtml(n.node_id) + '">删除</button>';
        } else {
          actions = '<button class="btn btn-ghost btn-sm" data-an-meta="' + this.escapeHtml(n.node_id) + '">编辑</button>' +
            '<button class="btn btn-ghost btn-sm" data-an-rename="' + this.escapeHtml(n.node_id) + '">改名</button>' +
            '<button class="btn btn-warning btn-sm" data-an-revoke="' + this.escapeHtml(n.node_id) + '">取消审核</button>' +
            '<button class="btn btn-danger btn-sm" data-an-delete="' + this.escapeHtml(n.node_id) + '">删除</button>';
        }
        return '<div class="node-card__top"><div>' +
            '<div class="node-name">' + this.escapeHtml(n.name || 'Node #' + n.id) + '</div>' +
            '<div class="node-addr mono">' + this.escapeHtml(n.host ? (n.host + (n.port ? ':' + n.port : '')) : '-') +
              ' · 捐赠者 ' + this.escapeHtml(n.donated_by || '匿名') + '</div>' +
            (n.description ? '<div class="cell-sub" style="margin-top:4px;">' + this.escapeHtml(n.description) + '</div>' : '') +
          '</div>' + badge + '</div>' +
          '<dl class="node-meta">' + meta.map(m =>
            '<div><dt>' + m[0] + '</dt><dd>' + this.escapeHtml(m[1]) + '</dd></div>').join('') + '</dl>' +
          '<div class="node-actions">' + actions + '</div>';
      });
      this._bindAdminNodeActions(grid);
    } catch (e) {
      if (!grid.querySelector('[data-node-id]')) {
        grid.innerHTML = '<div class="empty-state"><div class="empty-text">加载失败</div></div>';
      }
    }
  },

  _bindAdminNodeActions(grid) {
    if (grid._cfrpAdminBound) return;
    grid._cfrpAdminBound = true;
    grid.addEventListener('click', (e) => {
      const b = e.target.closest('[data-an-approve],[data-an-reject],[data-an-meta],[data-an-rename],[data-an-revoke],[data-an-delete]');
      if (!b || !grid.contains(b)) return;
      const id = b.getAttribute('data-an-approve') || b.getAttribute('data-an-reject')
        || b.getAttribute('data-an-meta') || b.getAttribute('data-an-rename')
        || b.getAttribute('data-an-revoke') || b.getAttribute('data-an-delete');
      if (b.hasAttribute('data-an-approve')) this.approveNode(id, true);
      else if (b.hasAttribute('data-an-reject') || b.hasAttribute('data-an-revoke')) this.approveNode(id, false);
      else if (b.hasAttribute('data-an-meta')) this.adminEditNodeMeta(id);
      else if (b.hasAttribute('data-an-rename')) this.editNodeName(id);
      else this.confirmDeleteNode(id);
    });
  },

  // —— 兑换码管理 ——
  async loadAdminCodes() {
    const tbody = document.getElementById('adminCodeTableBody');
    try {
      const data = await this.api('GET', '/api/admin/redeem-codes');
      const codes = data.codes ?? data ?? [];
      if (!codes.length) {
        tbody.innerHTML = '<tr><td colspan="6"><div class="empty-state"><div class="empty-text">还没有兑换码</div><div class="empty-sub">生成一张发给用户，即可兑换对应积分</div></div></td></tr>';
        return;
      }
      tbody.innerHTML = codes.map(c => {
        const used = Number(c.is_used ?? c.used) === 1;
        return '<tr>' +
          '<td class="mono">' + (c.id ?? '-') + '</td>' +
          '<td><code class="code-chip">' + this.escapeHtml(c.code || '-') + '</code></td>' +
          '<td>' + this.fmtNum(c.points) + '</td>' +
          '<td>' + (used
            ? '<span class="badge badge-muted">已使用' + (c.used_by_name ? ' · ' + this.escapeHtml(c.used_by_name) : '') + '</span>'
            : '<span class="badge badge-success">未使用</span>') + '</td>' +
          '<td class="mono cell-sub">' + this.escapeHtml(String(c.created_at || '-').slice(0, 10)) + '</td>' +
          '<td><button class="btn btn-danger btn-xs" data-code-delete="' + c.id + '">删除</button></td>' +
        '</tr>';
      }).join('');
      tbody.querySelectorAll('[data-code-delete]').forEach(b =>
        b.addEventListener('click', () => this.adminDeleteCode(b.getAttribute('data-code-delete'))));
    } catch (e) {
      tbody.innerHTML = '<tr><td colspan="6"><div class="empty-state"><div class="empty-text">加载失败</div></div></td></tr>';
    }
  },

  async createRedeemCode() {
    const code = document.getElementById('adminCodeInput').value.trim();
    const points = parseInt(document.getElementById('adminCodePoints').value, 10);
    if (!points || points <= 0) { this.showToast('请输入有效的积分值', 'warning'); return; }
    const body = { points: points };
    if (code) body.code = code;
    try {
      const res = await this.api('POST', '/api/admin/redeem-codes', body);
      this.showToast('兑换码已生成' + (res.code ? '：' + res.code : ''), 'success');
      document.getElementById('adminCodeInput').value = '';
      document.getElementById('adminCodePoints').value = '';
      this.loadAdminCodes();
    } catch (e) { /* 已提示 */ }
  },

  adminDeleteCode(id) {
    this.showConfirm('确定要删除兑换码 #' + id + ' 吗？', () => {
      this.api('DELETE', '/api/admin/redeem-codes/' + id).then(() => {
        this.showToast('兑换码已删除', 'success');
        this.loadAdminCodes();
      }).catch(() => {});
    }, '删除兑换码', true);
  },

  // —— 积分调整 ——
  async loadAdminMembershipLevels() {
    const sel = document.getElementById('adminMemberLevel');
    if (!sel) return;
    try {
      const data = await this.api('GET', '/api/membership/levels');
      const list = data.levels ?? data ?? [];
      if (!list.length) return;
      sel.innerHTML = list.map(l =>
        '<option value="' + this.escapeHtml(l.id) + '">' +
          this.escapeHtml(this.memberLabel(l.level_name || l.name || ('等级 ' + l.id))) +
          (l.points_required ? '（' + this.fmtNum(l.points_required) + ' 积分档）' : '') + '</option>'
      ).join('');
      // 选中后按等级默认有效期自动填天数（1–3650 内）
      const applyDays = () => {
        const lit = sel.options[sel.selectedIndex];
        const lv = list.find(x => String(x.id) === sel.value);
        const daysEl = document.getElementById('adminMemberDays');
        if (!lv || !daysEl) return;
        const d = Number(lv.duration_days) || 30;
        daysEl.value = d > 0 ? Math.min(d, 3650) : (lit ? 30 : 30);
      };
      sel.addEventListener('change', applyDays);
      applyDays();
    } catch (e) { /* 保留静态兜底项 */ }
  },

  async adminAdjustPoints() {
    const userId = document.getElementById('adminPointsUserId').value.trim();
    const points = parseInt(document.getElementById('adminPointsValue').value, 10);
    if (!userId) { this.showToast('请输入用户 ID', 'warning'); return; }
    if (isNaN(points) || points < 0) { this.showToast('积分必须为非负整数', 'warning'); return; }
    try {
      const res = await this.api('PUT', '/api/admin/users/' + encodeURIComponent(userId) + '/points', { points: points });
      this.showToast(res.message || '积分已更新', 'success');
      document.getElementById('adminPointsUserId').value = '';
      document.getElementById('adminPointsValue').value = '';
      this.loadAdminUsers();
    } catch (e) { /* 已提示 */ }
  },

  async adminAdjustMembership() {
    const userId = document.getElementById('adminMemberUserId').value.trim();
    const levelId = parseInt(document.getElementById('adminMemberLevel').value, 10);
    const days = parseInt(document.getElementById('adminMemberDays').value, 10);
    if (!userId) { this.showToast('请输入用户 ID', 'warning'); return; }
    if (isNaN(levelId)) { this.showToast('请选择会员等级', 'warning'); return; }
    if (isNaN(days) || (days !== 99999 && (days < 1 || days > 3650))) { this.showToast('有效期需在 1–3650 天，或选择永久', 'warning'); return; }
    try {
      const res = await this.api('PUT', '/api/admin/users/' + encodeURIComponent(userId) + '/membership', { level_id: levelId, days: days });
      this.showToast(res.message || '会员已更新', 'success');
      document.getElementById('adminMemberUserId').value = '';
      this.loadAdminUsers();
    } catch (e) { /* 已提示 */ }
  },

  // —— 流量监控 ——
  setTrafficRange(h) {
    this.trafficRange = h;
    document.querySelectorAll('.tr-btn[data-hours]').forEach(b => {
      const on = Number(b.dataset.hours) === h;
      b.classList.toggle('active', on);
      b.setAttribute('aria-pressed', on ? 'true' : 'false');
    });
    this.loadTraffic();
  },

  fmtAxis(v) {
    if (v >= 1048576) return (v / 1048576).toFixed(1) + 'M';
    if (v >= 1024) return Math.round(v / 1024) + 'K';
    return Math.round(v) + 'B';
  },

  fmtSpeed(bps) {
    const v = Number(bps);
    if (!Number.isFinite(v)) return '-';
    if (v >= 1048576) return (v / 1048576).toFixed(2) + ' MB/s';
    if (v >= 1024) return (v / 1024).toFixed(1) + ' KB/s';
    return Math.round(v) + ' B/s';
  },

  smoothPath(pts) {
    if (pts.length < 2) return '';
    let d = 'M' + pts[0][0] + ',' + pts[0][1];
    for (let i = 0; i < pts.length - 1; i++) {
      const p0 = pts[Math.max(0, i - 1)], p1 = pts[i], p2 = pts[i + 1],
            p3 = pts[Math.min(pts.length - 1, i + 2)];
      const c1x = p1[0] + (p2[0] - p0[0]) / 6, c1y = p1[1] + (p2[1] - p0[1]) / 6;
      const c2x = p2[0] - (p3[0] - p1[0]) / 6, c2y = p2[1] - (p3[1] - p1[1]) / 6;
      d += 'C' + c1x.toFixed(1) + ',' + c1y.toFixed(1) + ' ' + c2x.toFixed(1) + ',' + c2y.toFixed(1) + ' ' + p2[0].toFixed(1) + ',' + p2[1].toFixed(1);
    }
    return d;
  },

  userTrafficRange: 24,

  setUserTrafficRange(h) {
    this.userTrafficRange = h;
    document.querySelectorAll('[data-uthours]').forEach(b => {
      const on = Number(b.dataset.uthours) === h;
      b.classList.toggle('active', on);
      b.setAttribute('aria-pressed', on ? 'true' : 'false');
    });
    this.loadUserTraffic(h);
  },

  async loadUserTraffic(hours) {
    const wrap = document.getElementById('userTrafficChart');
    if (!wrap) return;
    const h = hours || this.userTrafficRange || 24;
    try {
      const data = await this.api('GET', '/api/stats/user-traffic?hours=' + h);
      const pts = data.points || [];
      if (pts.length < 2) {
        wrap.innerHTML = '<div class="empty-state"><div class="empty-text">还没有流量曲线</div><div class="empty-sub">节点心跳到达后，这里会出现上下行曲线</div></div>';
        return;
      }
      const W = Math.max(300, Math.round(wrap.clientWidth || 0)), H = W < 520 ? 220 : 240,
        PADL = W < 520 ? 46 : 52, PADR = 14, PADT = 14, PADB = 26;
      const iw = W - PADL - PADR, ih = H - PADT - PADB;
      const maxV = Math.max(1, ...pts.map(p => Math.max(p.up, p.down))) * 1.12;
      const X = i => PADL + (iw * i) / Math.max(1, pts.length - 1);
      const Y = v => PADT + ih - (ih * v) / maxV;
      const upPath = this.smoothPath(pts.map((p, i) => [X(i), Y(p.up)]));
      const dnPath = this.smoothPath(pts.map((p, i) => [X(i), Y(p.down)]));
      const area = upPath + 'L' + X(pts.length - 1) + ',' + (PADT + ih) + 'L' + PADL + ',' + (PADT + ih) + 'Z';
      const gridY = [0.25, 0.5, 0.75].map(k => PADT + ih * k);
      const grid = gridY.map(y => '<line class="grid-line" x1="' + PADL + '" y1="' + y + '" x2="' + (W - PADR) + '" y2="' + y + '"/>').join('');
      const gridLbl = gridY.map((y, i) => '<text class="axis-label axis-y" x="' + (PADL - 8) + '" y="' + (y + 3) + '" text-anchor="end">' + this.fmtBytes(maxV * (1 - [0.25, 0.5, 0.75][i])) + '</text>').join('');
      let xLbl = '';
      const n = Math.min(5, pts.length);
      const step = Math.max(1, Math.floor((pts.length - 1) / Math.max(1, n - 1)));
      let lastLabelX = -Infinity;
      pts.forEach((p, i) => {
        if (i % step !== 0 && i !== pts.length - 1) return;
        const x = X(i);
        if (i > 0 && x - lastLabelX < 46) return;
        lastLabelX = x;
        const d = new Date(p.t);
        const lab = h >= 168 ? (d.getMonth() + 1) + '/' + d.getDate()
          : String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0');
        const anchor = i === 0 ? 'start' : (i === pts.length - 1 ? 'end' : 'middle');
        xLbl += '<text class="axis-label axis-x" x="' + x + '" y="' + (H - 8) + '" text-anchor="' + anchor + '">' + lab + '</text>';
      });
      wrap.innerHTML =
        '<div class="traffic-legend" style="margin-bottom:6px;">' +
          '<span class="lg"><i class="lg-line lg-up"></i>今日上传</span>' +
          '<span class="lg"><i class="lg-line lg-down"></i>今日下载</span>' +
        '</div>' +
        '<svg viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="我的流量折线图">' +
          grid + gridLbl + xLbl +
          '<path class="t-fill fadein" d="' + area + '"/>' +
          '<path class="tline t-down draw" style="--len:' + Math.ceil(W * 2) + '" d="' + dnPath + '"/>' +
          '<path class="tline t-up draw" style="--len:' + Math.ceil(W * 2) + '" d="' + upPath + '"/>' +
        '</svg>';
    } catch (e) {
      wrap.innerHTML = '<div class="empty-state"><div class="empty-text">加载流量失败</div></div>';
    }
  },

  async loadTraffic(silent) {
    const wrap = document.getElementById('trafficChart');
    if (!wrap) return;
    try {
      const data = await this.api('GET', '/api/stats/traffic?hours=' + this.trafficRange);
      const pts = data.points || [];
      const sig = this.trafficRange + '|' + Math.round(wrap.clientWidth || 0) + '|' + JSON.stringify(pts);
      if (sig === this._trafficSig) return;
      this._trafficSig = sig;
      this._trafficPts = pts;
      const setSummary = (last) => {
        document.getElementById('trafficUpNow').textContent = last ? this.fmtSpeed(last.up) : '-';
        document.getElementById('trafficDownNow').textContent = last ? this.fmtSpeed(last.down) : '-';
        document.getElementById('trafficPeak').innerHTML =
          this.fmtSpeed(data.peak_up) + ' <span class="peak-sep">/</span> ' + this.fmtSpeed(data.peak_down);
        document.getElementById('trafficAvg').textContent = this.fmtSpeed(data.avg_down);
        document.getElementById('trafficTip').textContent =
          '采样 ' + pts.length + ' 点 · ' + this.trafficRange + ' 小时窗口';
      };
      if (pts.length < 2) {
        wrap.innerHTML = '<div class="empty-state"><div class="empty-text">暂无流量数据</div><div class="empty-sub">节点心跳到达后，这里会出现上下行曲线</div></div>';
        setSummary(null);
        return;
      }
      const W = Math.max(300, Math.round(wrap.clientWidth || 0)), H = W < 520 ? 220 : 260,
        PADL = W < 520 ? 46 : 56, PADR = 16, PADT = 14, PADB = 26;
      const iw = W - PADL - PADR, ih = H - PADT - PADB;
      const maxV = Math.max(1, ...pts.map(p => Math.max(p.up, p.down))) * 1.12;
      const X = i => PADL + (iw * i) / Math.max(1, pts.length - 1);
      const Y = v => PADT + ih - (ih * v) / maxV;

      const upPts = pts.map((p, i) => [X(i), Y(p.up)]);
      const dnPts = pts.map((p, i) => [X(i), Y(p.down)]);
      const upPath = this.smoothPath(upPts);
      const dnPath = this.smoothPath(dnPts);
      const areaPath = upPath + 'L' + X(pts.length - 1).toFixed(1) + ',' + (PADT + ih) +
                       'L' + PADL + ',' + (PADT + ih) + 'Z';

      const gridY = [0.25, 0.5, 0.75].map(k => PADT + ih * k);
      const gridLines = gridY.map(y =>
        '<line class="grid-line" x1="' + PADL + '" y1="' + y + '" x2="' + (W - PADR) + '" y2="' + y + '"/>').join('');
      const gridLbl = gridY.map((y, i) => {
        const v = maxV * (1 - [0.25, 0.5, 0.75][i]);
        return '<text class="axis-label axis-y" x="' + (PADL - 8) + '" y="' + (y + 3) + '" text-anchor="end">' + this.fmtAxis(v) + '</text>';
      }).join('');
      let xLbl = '';
      {
        const n = Math.min(5, pts.length);
        const step = Math.max(1, Math.floor((pts.length - 1) / Math.max(1, n - 1)));
        let lastLabelX = -Infinity;
        pts.forEach((p, i) => {
          if (i % step !== 0 && i !== pts.length - 1) return;
          const x = X(i);
          if (i > 0 && x - lastLabelX < 46) return;
          lastLabelX = x;
          const d = new Date(p.t);
          const lab = this.trafficRange >= 168
            ? (d.getMonth() + 1) + '/' + d.getDate()
            : String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0');
          const anchor = i === 0 ? 'start' : (i === pts.length - 1 ? 'end' : 'middle');
          xLbl += '<text class="axis-label axis-x" x="' + x + '" y="' + (H - 8) + '" text-anchor="' + anchor + '">' + lab + '</text>';
        });
      }

      const last = pts[pts.length - 1];
      const lastDot = '<circle class="chdot chdot-down" cx="' + X(pts.length - 1) + '" cy="' + Y(last.down).toFixed(1) + '"/>' +
                      '<circle class="chdot chdot-up" cx="' + X(pts.length - 1) + '" cy="' + Y(last.up).toFixed(1) + '"/>';

      wrap.innerHTML =
        '<svg viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="节点流量折线图">' +
          gridLines + gridLbl + xLbl +
          '<path class="t-fill" d="' + areaPath + '"/>' +
          '<path class="tline t-down draw" style="--len:' + Math.ceil(W * 2.2) + '" d="' + dnPath + '"/>' +
          '<path class="tline t-up draw" style="--len:' + Math.ceil(W * 2.2) + '" d="' + upPath + '"/>' +
          lastDot +
          '<rect class="hover-catch" x="' + PADL + '" y="0" width="' + iw + '" height="' + H + '" fill="transparent"/>' +
        '</svg>' +
        '<div class="traffic-hover" id="trafficHover" hidden>' +
          '<div class="traffic-hover__t mono"></div>' +
          '<div class="traffic-hover__r"><i class="lg-line lg-up"></i><span class="hv-up mono"></span></div>' +
          '<div class="traffic-hover__r"><i class="lg-line lg-down"></i><span class="hv-down mono"></span></div>' +
        '</div>';
      if (silent) {
        wrap.querySelectorAll('.draw, .fadein').forEach(el => el.classList.remove('draw', 'fadein'));
      }

      // 悬停提示：找最近采样点
      const svg = wrap.querySelector('svg');
      const hover = document.getElementById('trafficHover');
      const catchArea = wrap.querySelector('.hover-catch');
      if (svg && hover && catchArea) {
        catchArea.addEventListener('mousemove', (ev) => {
          const rect = svg.getBoundingClientRect();
          const scale = rect.width / W;
          const mx = (ev.clientX - rect.left) / scale;
          let best = 0, bestD = Infinity;
          pts.forEach((p, i) => {
            const d = Math.abs(X(i) - mx);
            if (d < bestD) { bestD = d; best = i; }
          });
          const p = pts[best];
          const d = new Date(p.t);
          hover.querySelector('.traffic-hover__t').textContent =
            String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0');
          hover.querySelector('.hv-up').textContent = this.fmtSpeed(p.up);
          hover.querySelector('.hv-down').textContent = this.fmtSpeed(p.down);
          hover.hidden = false;
          const px = X(best) * scale;
          const flip = px > rect.width - 140;
          hover.style.left = (px + (flip ? -12 : 12)) + 'px';
          hover.style.top = '10px';
          hover.style.transform = 'translateX(' + (flip ? '-100%' : '0') + ')';
          svg.querySelectorAll('.chdot.hover').forEach(c => c.remove());
          svg.insertAdjacentHTML('beforeend',
            '<circle class="chdot hover chdot-down" cx="' + X(best).toFixed(1) + '" cy="' + Y(p.down).toFixed(1) + '"/>' +
            '<circle class="chdot hover chdot-up" cx="' + X(best).toFixed(1) + '" cy="' + Y(p.up).toFixed(1) + '"/>');
        });
        catchArea.addEventListener('mouseleave', () => {
          hover.hidden = true;
          svg.querySelectorAll('.chdot.hover').forEach(c => c.remove());
        });
      }

      setSummary(last);
    } catch (e) {
      wrap.innerHTML = '<div class="empty-state"><div class="empty-text">加载流量数据失败</div></div>';
    }
  },

  // —— 证书管理 ——
  async loadAdminCerts() {
    const tbody = document.getElementById('certTableBody');
    if (!tbody) return;
    try {
      const data = await this.api('GET', '/api/admin/certs');
      const items = data.items || [];
      this._certs = items;
      if (!items.length) {
        tbody.innerHTML = '<tr><td colspan="5"><div class="empty-state"><div class="empty-text">还没有证书</div>' +
          '<div class="empty-sub">在上方粘贴或上传 PEM 证书与私钥后保存</div></div></td></tr>';
        return;
      }
      tbody.innerHTML = items.map(c => {
        const id = c.id;
        return '<tr>' +
          '<td><div class="cell-main">' + this.escapeHtml(c.name || ('证书 #' + id)) + '</div>' +
            '<div class="cell-sub mono">#' + this.escapeHtml(String(id)) + '</div></td>' +
          '<td class="mono">' + this.escapeHtml(c.domain || '-') + '</td>' +
          '<td class="mono cell-sub">' + this.escapeHtml(String(c.created_at || '-')) + '</td>' +
          '<td class="mono cell-sub">' + this.escapeHtml(String(c.updated_at || '-')) + '</td>' +
          '<td><div class="btn-group">' +
            '<a class="btn btn-ghost btn-xs" href="/api/admin/certs/' + encodeURIComponent(id) + '/download?part=cert" target="_blank" rel="noopener">下载证书</a>' +
            '<a class="btn btn-ghost btn-xs" href="/api/admin/certs/' + encodeURIComponent(id) + '/download?part=key" target="_blank" rel="noopener">下载私钥</a>' +
            '<button class="btn btn-ghost btn-xs" data-cert-edit="' + this.escapeHtml(String(id)) + '">编辑</button>' +
            '<button class="btn btn-danger btn-xs" data-cert-delete="' + this.escapeHtml(String(id)) + '">删除</button>' +
          '</div></td>' +
        '</tr>';
      }).join('');
      tbody.querySelectorAll('[data-cert-edit]').forEach(b =>
        b.addEventListener('click', () => this.editCert(b.getAttribute('data-cert-edit'))));
      tbody.querySelectorAll('[data-cert-delete]').forEach(b =>
        b.addEventListener('click', () => this.deleteCert(b.getAttribute('data-cert-delete'))));
    } catch (e) {
      tbody.innerHTML = '<tr><td colspan="5"><div class="empty-state"><div class="empty-text">证书列表加载失败</div></div></td></tr>';
    }
  },

  editCert(id) {
    const c = (this._certs || []).find(x => String(x.id) === String(id));
    if (!c) { this.showToast('未找到证书', 'error'); return; }
    this._certEditId = c.id;
    const set = (elId, value) => { const el = document.getElementById(elId); if (el) el.value = value; };
    set('certName', c.name || '');
    set('certDomain', c.domain || '');
    set('certPem', '');
    set('certKeyPem', '');
    const title = document.getElementById('certFormTitle');
    if (title) title.textContent = '编辑证书 · ' + (c.name || ('#' + c.id));
    const cancel = document.getElementById('certCancelBtn');
    if (cancel) cancel.style.display = '';
    const status = document.getElementById('certFormStatus');
    if (status) { status.textContent = '留空证书/私钥 PEM 表示保持原有内容不变'; status.style.color = ''; }
    const card = document.getElementById('certFormCard');
    if (card && card.scrollIntoView) card.scrollIntoView({ behavior: 'smooth', block: 'start' });
  },

  resetCertForm() {
    this._certEditId = null;
    ['certName', 'certDomain', 'certPem', 'certKeyPem', 'certCertFile', 'certKeyFile'].forEach(id => {
      const el = document.getElementById(id);
      if (el) el.value = '';
    });
    const title = document.getElementById('certFormTitle');
    if (title) title.textContent = '新增证书';
    const cancel = document.getElementById('certCancelBtn');
    if (cancel) cancel.style.display = 'none';
    const status = document.getElementById('certFormStatus');
    if (status) { status.textContent = ''; status.style.color = ''; }
  },

  readCertFile(input, targetId) {
    const file = input && input.files && input.files[0];
    const target = document.getElementById(targetId);
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      if (target) target.value = String(reader.result || '');
      this.showToast('已读取 ' + file.name, 'success');
    };
    reader.onerror = () => this.showToast('读取文件失败', 'error');
    reader.readAsText(file);
    input.value = '';
  },

  async saveCert() {
    const val = id => { const el = document.getElementById(id); return el ? String(el.value || '').trim() : ''; };
    const name = val('certName');
    const domain = val('certDomain');
    const certPem = val('certPem');
    const keyPem = val('certKeyPem');
    const status = document.getElementById('certFormStatus');
    const setStatus = (msg, isErr) => {
      if (!status) return;
      status.textContent = msg || '';
      status.style.color = isErr ? 'var(--err)' : '';
    };
    if (!name) { setStatus('请填写证书名称', true); this.showToast('请填写证书名称', 'warning'); return; }
    if (!domain) { setStatus('请填写域名', true); this.showToast('请填写域名', 'warning'); return; }
    if (!this._certEditId && !certPem) { setStatus('请粘贴或上传证书 PEM', true); this.showToast('请填写证书 PEM', 'warning'); return; }
    if (!this._certEditId && !keyPem) { setStatus('请粘贴或上传私钥 PEM', true); this.showToast('请填写私钥 PEM', 'warning'); return; }
    const payload = { name: name, domain: domain };
    if (certPem) payload.cert_pem = certPem;
    if (keyPem) payload.key_pem = keyPem;
    const btn = document.getElementById('certSaveBtn');
    if (btn) btn.disabled = true;
    setStatus('保存中…');
    try {
      if (this._certEditId) {
        await this.api('PUT', '/api/admin/certs/' + encodeURIComponent(this._certEditId), payload);
      } else {
        await this.api('POST', '/api/admin/certs', payload);
      }
      this.showToast(this._certEditId ? '证书已更新' : '证书已保存', 'success');
      this.resetCertForm();
      this.loadAdminCerts();
    } catch (e) {
      setStatus((e && e.message) || '保存失败', true);
    } finally {
      if (btn) btn.disabled = false;
    }
  },

  deleteCert(id) {
    const c = (this._certs || []).find(x => String(x.id) === String(id)) || {};
    this.showConfirm('确定删除证书「' + (c.name || ('#' + id)) + '」吗？删除后相关下载与使用将失效。', () => {
      this.api('DELETE', '/api/admin/certs/' + encodeURIComponent(id)).then(() => {
        this.showToast('证书已删除', 'success');
        if (String(this._certEditId) === String(id)) this.resetCertForm();
        this.loadAdminCerts();
      }).catch(() => {});
    }, '删除证书', true);
  },

  // —— FRPS 控制 ——
  async loadAdminCertificate() {
    const el = document.getElementById('adminCertCard');
    if (!el) return;
    try {
      const c = await this.api('GET', '/api/admin/certificate');
      if (!c.found) {
        el.innerHTML = '<h3>HTTPS 证书</h3><p class="card-sub">' +
          this.escapeHtml(c.message || '未找到证书文件，可设置 CLOUDFRP_CERT_PATH') + '</p>';
        return;
      }
      if (c.error) {
        el.innerHTML = '<h3>HTTPS 证书</h3><p class="card-sub">证书读取失败：' +
          this.escapeHtml(c.error) + '</p>';
        return;
      }
      const rows = [
        ['域名', c.domain || '-'],
        ['提供商', c.issuer || '-'],
        ['签发时间', String(c.not_before || '-')],
        ['到期时间', String(c.not_after || '-')],
        ['剩余天数', c.days_left != null ? (c.days_left + ' 天' + (c.expired ? '（已过期）' : '')) : '-'],
        ['私钥', c.has_private_key ? '已检测到' : '未找到（启用 HTTPS 需要私钥）'],
        ['文件', c.path || '-'],
      ];
      el.innerHTML = '<h3>HTTPS 证书</h3>' +
        '<div class="table-wrap"><table><tbody>' +
        rows.map(r => '<tr><td class="cell-sub" style="width:120px;">' + r[0] +
          '</td><td class="mono">' + this.escapeHtml(r[1]) + '</td></tr>').join('') +
        '</tbody></table></div>';
    } catch (e) {
      el.innerHTML = '<h3>HTTPS 证书</h3><p class="card-sub">加载证书信息失败</p>';
    }
  },

  async loadAdminFRPS() {
    const card = document.getElementById('adminFRPSCard');
    let srv;
    try {
      srv = await this.api('GET', '/api/server/status');
    } catch (e) {
      card.innerHTML = '<div class="empty-state"><div class="empty-text">加载 FRPS 状态失败</div></div>';
      return;
    }
    const running = srv.running === true;
    const sig = (running ? '1' : '0') + '|' + String(srv.port ?? '');
    if (sig === this._frpsSig) return;
    if (card.matches(':hover') || card.contains(document.activeElement)) return;
    this._frpsSig = sig;
    card.innerHTML =
      '<div class="frps-row">' +
        '<div class="frps-state">' +
          '<span class="dot ' + (running ? 'dot-success' : 'dot-error') + '"></span>' +
          '<div><div class="frps-state__t">' + (running ? 'frps 运行中' : 'frps 已停止') + '</div>' +
          '<div class="frps-state__s mono">监听端口 ' + this.escapeHtml(String(srv.port ?? 7000)) + ' · frpc 连接本机该端口</div></div>' +
        '</div>' +
        '<div class="btn-group">' +
          '<button class="btn btn-secondary btn-sm" id="frpsStopBtn"' + (running ? '' : ' disabled') + '>停止</button>' +
          '<button class="btn btn-primary btn-sm" id="frpsStartBtn"' + (running ? ' disabled' : '') + '>启动</button>' +
        '</div>' +
      '</div>';
    document.getElementById('frpsStartBtn').addEventListener('click', () => this.frpsToggle('start'));
    document.getElementById('frpsStopBtn').addEventListener('click', () => this.frpsToggle('stop'));
  },

  async frpsToggle(action) {
    try {
      const res = await this.api('POST', '/api/frps/' + action);
      this.showToast(res.message || (action === 'start' ? 'frps 已启动' : 'frps 已停止'), res.success === false ? 'warning' : 'success');
      this.loadAdminFRPS();
      this.loadDashboard();
    } catch (e) { /* 已提示 */ }
  },
};

// ===== 初始化 =====
document.addEventListener('DOMContentLoaded', () => {
  // 签到弹窗初始模板（供 closeCheckin 复原）
  const body = document.getElementById('checkinModalBody');
  if (body) appState._checkinTpl = body.innerHTML;
  appState.init();
});
