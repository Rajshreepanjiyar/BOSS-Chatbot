/* ==========================================================================
   XYZ AI Assistant — Authentication Controller
   Manages: auth state, session persistence, UI overlay, sidebar footer.
   Zero changes required in script.js — chatbot works for guests & auth users.
   ========================================================================== */

(function () {
    'use strict';

    // -----------------------------------------------------------------------
    // Session storage key
    // -----------------------------------------------------------------------
    const SESSION_KEY = 'xyz_auth_session';

    // -----------------------------------------------------------------------
    // Internal state
    // -----------------------------------------------------------------------
    let _session = null; // { access_token, refresh_token, user: { id, email } }

    // -----------------------------------------------------------------------
    // Public API — accessible globally as window.authState
    // -----------------------------------------------------------------------
    window.authState = {
        get isAuthenticated() { return !!_session; },
        get isGuest()         { return !_session; },
        get user()            { return _session ? _session.user : null; },
        get accessToken()     { return _session ? _session.access_token : null; },
        /** Returns Authorization header object, or empty object for guests. */
        getHeaders() {
            return _session && _session.access_token
                ? { Authorization: 'Bearer ' + _session.access_token }
                : {};
        },
    };

    // -----------------------------------------------------------------------
    // Session helpers (sessionStorage — survives page nav, cleared on tab close)
    // -----------------------------------------------------------------------
    function _saveSession(data) {
        _session = data;
        try { sessionStorage.setItem(SESSION_KEY, JSON.stringify(data)); } catch (_) {}
    }

    function _loadSession() {
        try {
            const raw = sessionStorage.getItem(SESSION_KEY);
            if (raw) _session = JSON.parse(raw);
        } catch (_) { _session = null; }
    }

    function _clearSession() {
        _session = null;
        try { sessionStorage.removeItem(SESSION_KEY); } catch (_) {}
    }

    // -----------------------------------------------------------------------
    // DOM helpers
    // -----------------------------------------------------------------------
    function _esc(str) {
        return String(str)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;');
    }

    function _showError(id, msg, isSuccess = false) {
        const el = document.getElementById(id);
        if (!el) return;
        el.textContent = msg;
        el.classList.remove('hidden', 'success-msg');
        if (isSuccess) el.classList.add('success-msg');
    }

    function _hideError(id) {
        const el = document.getElementById(id);
        if (el) el.classList.add('hidden');
    }

    function _setLoading(btnId, loading, label) {
        const btn = document.getElementById(btnId);
        if (!btn) return;
        btn.disabled = loading;
        if (loading) {
            btn.dataset.origLabel = btn.textContent;
            btn.innerHTML = '<i class="fa-solid fa-spinner fa-spin"></i>\u00a0' + label;
        } else {
            btn.textContent = btn.dataset.origLabel || label;
        }
    }

    // -----------------------------------------------------------------------
    // View switching
    // -----------------------------------------------------------------------
    const VIEW_IDS = ['auth-landing', 'auth-login', 'auth-signup', 'auth-confirm-email'];

    function _showView(id) {
        VIEW_IDS.forEach(v => {
            const el = document.getElementById(v);
            if (el) el.classList.toggle('hidden', v !== id);
        });
    }

    function _showOverlay() {
        const o = document.getElementById('auth-overlay');
        if (o) o.classList.remove('hidden');
    }

    function _hideOverlay() {
        const o = document.getElementById('auth-overlay');
        if (o) o.classList.add('hidden');
    }

    // -----------------------------------------------------------------------
    // Sidebar footer — updated after every auth state change
    // -----------------------------------------------------------------------
    function _updateSidebarFooter() {
        const footer = document.querySelector('.sidebar-footer');
        if (!footer) return;

        if (_session && _session.user) {
            const email   = _session.user.email || 'User';
            const initial = email.charAt(0).toUpperCase();
            footer.innerHTML = `
                <div class="user-profile">
                    <div class="avatar auth-user-avatar" title="${_esc(email)}">${_esc(initial)}</div>
                    <div class="profile-info">
                        <div class="profile-name" title="${_esc(email)}" style="max-width:140px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${_esc(email)}</div>
                        <div class="profile-status"><span class="status-dot"></span> Signed in</div>
                    </div>
                    <button class="icon-btn logout-btn" id="logout-btn" title="Logout">
                        <i class="fa-solid fa-arrow-right-from-bracket"></i>
                    </button>
                </div>`;
            document.getElementById('logout-btn').addEventListener('click', _doLogout);
        } else {
            // Guest mode
            footer.innerHTML = `
                <div class="user-profile">
                    <div class="avatar" title="Guest">
                        <i class="fa-solid fa-user-secret"></i>
                    </div>
                    <div class="profile-info">
                        <div class="profile-name">Guest</div>
                        <div class="profile-status"><span class="status-dot guest-dot"></span> Guest mode</div>
                    </div>
                    <button class="icon-btn" id="auth-signin-shortcut" title="Sign in" style="color:var(--accent-indigo)">
                        <i class="fa-solid fa-right-to-bracket"></i>
                    </button>
                </div>`;
            document.getElementById('auth-signin-shortcut').addEventListener('click', () => {
                _showOverlay();
                _showView('auth-landing');
            });
        }
    }

    // -----------------------------------------------------------------------
    // API calls — all through our FastAPI backend (never directly to Supabase)
    // -----------------------------------------------------------------------
    async function _apiSignup(email, password) {
        const res  = await fetch('/auth/signup', {
            method:  'POST',
            headers: { 'Content-Type': 'application/json' },
            body:    JSON.stringify({ email, password }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || 'Signup failed.');
        return data;
    }

    async function _apiLogin(email, password) {
        const res  = await fetch('/auth/login', {
            method:  'POST',
            headers: { 'Content-Type': 'application/json' },
            body:    JSON.stringify({ email, password }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || 'Login failed.');
        return data;
    }

    async function _apiLogout(token) {
        try {
            await fetch('/auth/logout', {
                method:  'POST',
                headers: { Authorization: 'Bearer ' + token },
            });
        } catch (_) { /* ignore — frontend session is already cleared */ }
    }

    async function _apiVerifySession(token) {
        const res = await fetch('/auth/me', {
            headers: { Authorization: 'Bearer ' + token },
        });
        return res.ok;
    }

    // -----------------------------------------------------------------------
    // Form: Signup
    // -----------------------------------------------------------------------
    async function _handleSignup(e) {
        e.preventDefault();
        _hideError('signup-error');

        const rawEmail = document.getElementById('signup-email').value || '';
        const password = document.getElementById('signup-password').value || '';
        const confirm  = document.getElementById('signup-confirm').value  || '';

        if (!rawEmail) return _showError('signup-error', 'Email is required.');
        if (rawEmail !== rawEmail.trim() || rawEmail.includes(' ')) {
            return _showError('signup-error', 'Invalid email format.');
        }
        const emailPattern = /^[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}$/;
        if (!emailPattern.test(rawEmail)) {
            return _showError('signup-error', 'Invalid email format.');
        }

        if (!password) return _showError('signup-error', 'Password is required.');
        if (password.length < 6) return _showError('signup-error', 'Password must be at least 6 characters.');
        const passPattern = /^(?=.*[A-Z])(?=.*[a-z])(?=.*\d)(?=.*[^A-Za-z0-9]).+$/;
        if (!passPattern.test(password)) {
            return _showError('signup-error', 'Password must contain at least one uppercase letter, one lowercase letter, one number, and one special character.');
        }
        if (password !== confirm) return _showError('signup-error', 'Passwords do not match.');

        _setLoading('signup-submit-btn', true, 'Creating account…');
        try {
            const data = await _apiSignup(rawEmail, password);

            if (data.status === 'confirm_email') {
                const msgEl = document.getElementById('confirm-email-msg');
                if (msgEl) msgEl.textContent = data.message;
                _showView('auth-confirm-email');
            } else {
                // No email confirmation required → navigate to login with hint
                _showView('auth-login');
                const emailInput = document.getElementById('login-email');
                if (emailInput) emailInput.value = rawEmail;
                _showError('login-error', '✓ Account created — please log in.', true);
            }
        } catch (err) {
            _showError('signup-error', err.message || 'Signup failed. Please try again.');
        } finally {
            _setLoading('signup-submit-btn', false, 'Create Account');
        }
    }

    // -----------------------------------------------------------------------
    // Password visibility toggle helpers
    // -----------------------------------------------------------------------
    function _initPasswordToggles() {
        document.querySelectorAll('.password-toggle-btn').forEach(function(btn) {
            btn.addEventListener('click', function(e) {
                e.preventDefault();
                const targetId = this.getAttribute('data-target');
                const input = document.getElementById(targetId);
                if (!input) return;
                const icon = this.querySelector('i');
                if (input.type === 'password') {
                    input.type = 'text';
                    if (icon) { icon.classList.remove('fa-eye'); icon.classList.add('fa-eye-slash'); }
                } else {
                    input.type = 'password';
                    if (icon) { icon.classList.remove('fa-eye-slash'); icon.classList.add('fa-eye'); }
                }
            });
        });
    }

    // -----------------------------------------------------------------------
    // Form: Login
    // -----------------------------------------------------------------------
    async function _handleLogin(e) {
        e.preventDefault();
        _hideError('login-error');

        const email    = (document.getElementById('login-email').value    || '').trim();
        const password =  document.getElementById('login-password').value || '';

        if (!email)    return _showError('login-error', 'Email is required.');
        if (!password) return _showError('login-error', 'Password is required.');

        _setLoading('login-submit-btn', true, 'Signing in…');
        try {
            const data = await _apiLogin(email, password);
            _saveSession(data);
            _hideOverlay();
            _updateSidebarFooter();
            // Refresh the chat sidebar so the user sees their own threads immediately.
            if (window.chatApp && typeof window.chatApp.fetchChatHistory === 'function') {
                window.chatApp.fetchChatHistory();
            }
        } catch (err) {
            _showError('login-error', err.message || 'Invalid email or password.');
        } finally {
            _setLoading('login-submit-btn', false, 'Login');
        }
    }

    // -----------------------------------------------------------------------
    // Logout
    // -----------------------------------------------------------------------
    async function _doLogout() {
        const token = _session ? _session.access_token : null;
        _clearSession();
        _updateSidebarFooter();
        if (token) _apiLogout(token); // fire-and-forget
        // Clear chat UI so the previous user's threads are not visible.
        if (window.chatApp && typeof window.chatApp.startNewChat === 'function') {
            window.chatApp.startNewChat();
        }
        _showOverlay();
        _showView('auth-landing');
    }

    // -----------------------------------------------------------------------
    // Guest
    // -----------------------------------------------------------------------
    function _handleGuest() {
        _clearSession();
        _hideOverlay();
        _updateSidebarFooter();
    }

    // -----------------------------------------------------------------------
    // Wire up events
    // -----------------------------------------------------------------------
    function _bindEvents() {
        _initPasswordToggles();

        // Landing
        _bind('auth-goto-login',   'click', () => _showView('auth-login'));
        _bind('auth-goto-signup',  'click', () => _showView('auth-signup'));
        _bind('auth-guest-btn',    'click', _handleGuest);

        // Login screen
        _bind('login-form',         'submit', _handleLogin);
        _bind('login-goto-signup',  'click',  () => _showView('auth-signup'));
        _bind('login-goto-guest',   'click',  _handleGuest);
        _bind('login-back-btn',     'click',  () => _showView('auth-landing'));

        // Signup screen
        _bind('signup-form',        'submit', _handleSignup);
        _bind('signup-goto-login',  'click',  () => _showView('auth-login'));
        _bind('signup-back-btn',    'click',  () => _showView('auth-landing'));

        // Email confirm screen
        _bind('confirm-goto-login', 'click',  () => _showView('auth-login'));
    }

    function _bind(id, event, handler) {
        const el = document.getElementById(id);
        if (el) el.addEventListener(event, handler);
    }

    // -----------------------------------------------------------------------
    // Init
    // -----------------------------------------------------------------------
    async function _init() {
        _loadSession();
        _bindEvents();

        if (_session && _session.access_token) {
            // Verify the stored session is still valid
            try {
                const ok = await _apiVerifySession(_session.access_token);
                if (ok) {
                    _hideOverlay();
                    _updateSidebarFooter();
                    return;
                }
            } catch (_) {
                // Network error — assume session is fine (offline tolerance)
                _hideOverlay();
                _updateSidebarFooter();
                return;
            }
            // Token rejected — clear and show auth screen
            _clearSession();
        }

        _showOverlay();
        _showView('auth-landing');
        _updateSidebarFooter();
    }

    // Run after DOM is ready
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', _init);
    } else {
        _init();
    }

})();
