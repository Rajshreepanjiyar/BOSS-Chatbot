/* ==========================================================================
   XYZ AI Assistant - JavaScript Frontend Controller
   ========================================================================== */

document.addEventListener('DOMContentLoaded', () => {
    // ---------------- State Variables ----------------
    let currentThreadId = null;
    let activePdfName = null;
    let isProcessing = false;

    // ---------------- DOM Element References ----------------
    const sidebar = document.getElementById('sidebar');
    const toggleSidebarBtn = document.getElementById('toggle-sidebar-btn');
    const closeSidebarBtn = document.getElementById('close-sidebar-btn');
    const newChatBtn = document.getElementById('new-chat-btn');
    const chatHistoryList = document.getElementById('chat-history-list');
    
    const chatTitle = document.getElementById('chat-title');
    const headerPdfIndicator = document.getElementById('header-pdf-indicator');
    const headerPdfName = document.getElementById('header-pdf-name');
    
    const messagesViewport = document.getElementById('messages-viewport');
    const welcomeScreen = document.getElementById('welcome-screen');
    const messagesList = document.getElementById('messages-list');
    
    const pdfChipBar = document.getElementById('pdf-chip-bar');
    const pdfChipName = document.getElementById('pdf-chip-name');
    const pdfChipStatus = document.getElementById('pdf-chip-status');
    const pdfChipRemove = document.getElementById('pdf-chip-remove');
    
    const chatbarContainer = document.getElementById('chatbar-container');
    const attachPdfBtn = document.getElementById('attach-pdf-btn');
    const pdfFileInput = document.getElementById('pdf-file-input');
    const userInput = document.getElementById('user-input');
    const sendBtn = document.getElementById('send-btn');

    // ---------------- Configure Marked.js ----------------
    marked.setOptions({
        highlight: function(code, lang) {
            if (lang && hljs.getLanguage(lang)) {
                return hljs.highlight(code, { language: lang }).value;
            }
            return hljs.highlightAuto(code).value;
        },
        breaks: true
    });

    // ---------------- Initial Setup ----------------
    initApp();

    function initApp() {
        fetchChatHistory();
        setupEventListeners();
        updateSendButtonVisibility();
    }

    // ---------------- Public API for auth.js ----------------
    // auth.js calls these after login/logout to keep the sidebar in sync.
    window.chatApp = {
        fetchChatHistory: fetchChatHistory,
        startNewChat: startNewChat,
    };

    // ---------------- Auth Header Helper ----------------
    function _authHeaders() {
        // window.authState is defined by auth.js (loaded first in index.html).
        // Returns { Authorization: 'Bearer <token>' } for signed-in users,
        // or {} for guests. Works even if auth.js hasn't run yet (safety guard).
        if (window.authState && typeof window.authState.getHeaders === 'function') {
            return window.authState.getHeaders();
        }
        return {};
    }

    // ---------------- Event Listeners ----------------
    function setupEventListeners() {
        // Sidebar Toggles
        if (toggleSidebarBtn) toggleSidebarBtn.addEventListener('click', () => sidebar.classList.toggle('collapsed'));
        if (closeSidebarBtn) closeSidebarBtn.addEventListener('click', () => sidebar.classList.add('collapsed'));
        if (newChatBtn) newChatBtn.addEventListener('click', startNewChat);

        // Textarea Auto-Resize & Controls
        userInput.addEventListener('input', () => {
            autoResizeTextarea();
            updateSendButtonVisibility();
        });

        userInput.addEventListener('keydown', (e) => {
            if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault();
                handleSendMessage();
            }
        });

        // Send Button Click
        sendBtn.addEventListener('click', handleSendMessage);

        // PDF Attachment Click
        attachPdfBtn.addEventListener('click', () => pdfFileInput.click());
        pdfFileInput.addEventListener('change', handlePdfFileSelect);
        pdfChipRemove.addEventListener('click', removeAttachedPdf);

        // Drag and Drop PDF onto Chatbar/Screen
        setupDragAndDrop();
    }

    // ---------------- Auto-Resize Textarea ----------------
    function autoResizeTextarea() {
        userInput.style.height = 'auto';
        const newHeight = Math.min(userInput.scrollHeight, 180);
        userInput.style.height = `${newHeight}px`;
    }

    function updateSendButtonVisibility() {
        const text = userInput.value.trim();
        if (text.length > 0) {
            sendBtn.disabled = false;
            sendBtn.classList.add('active');
        } else {
            sendBtn.disabled = true;
            sendBtn.classList.remove('active');
        }
    }

    // ---------------- Fetch & Render Chat History ----------------
    async function fetchChatHistory() {
        try {
            const res = await fetch('/api/threads', {
                headers: _authHeaders()
            });
            if (!res.ok) return;
            const data = await res.json();
            renderChatHistory(data.threads || []);
        } catch (err) {
            console.error('Failed to load chat history:', err);
        }
    }

    function renderChatHistory(threads) {
        chatHistoryList.innerHTML = '';
        if (threads.length === 0) {
            chatHistoryList.innerHTML = '<div style="padding: 12px; color: var(--text-muted); font-size: 0.8rem; text-align: center;">No previous chats</div>';
            return;
        }

        threads.forEach(thread => {
            const item = document.createElement('div');
            item.className = `history-item ${thread.thread_id === currentThreadId ? 'active' : ''}`;
            
            const titleText = thread.title || 'New Chat';
            const pdfBadge = thread.pdf_name ? '<i class="fa-solid fa-file-pdf" style="color: var(--pdf-accent); font-size: 0.8rem;"></i>' : '<i class="fa-regular fa-message"></i>';
            
            item.innerHTML = `
                <div class="history-title">
                    ${pdfBadge}
                    <span>${escapeHtml(titleText)}</span>
                </div>
                <button class="history-delete-btn" title="Delete Chat">
                    <i class="fa-solid fa-trash-can"></i>
                </button>
            `;

            item.addEventListener('click', (e) => {
                if (e.target.closest('.history-delete-btn')) {
                    e.stopPropagation();
                    deleteThread(thread.thread_id);
                } else {
                    loadThread(thread.thread_id);
                }
            });

            chatHistoryList.appendChild(item);
        });
    }

    // ---------------- Load Specific Conversation Thread ----------------
    async function loadThread(threadId) {
        if (isProcessing) return;
        try {
            const res = await fetch(`/api/threads/${threadId}/messages`, {
                headers: _authHeaders()
            });
            if (!res.ok) {
                if (res.status === 403) {
                    console.warn('Access denied to thread:', threadId);
                    return;
                }
                return;
            }
            const data = await res.json();

            currentThreadId = threadId;
            chatTitle.textContent = data.title || 'New Chat';
            
            // Set PDF state
            if (data.pdf_name) {
                showPdfChip(data.pdf_name);
            } else {
                hidePdfChip();
            }

            // Clear and render messages
            messagesList.innerHTML = '';
            if (data.messages && data.messages.length > 0) {
                welcomeScreen.style.display = 'none';
                data.messages.forEach(msg => appendMessage(msg.role, msg.content));
            } else {
                welcomeScreen.style.display = 'flex';
            }

            fetchChatHistory();
            scrollToBottom();
        } catch (err) {
            console.error('Error loading thread:', err);
        }
    }

    // ---------------- Start New Chat ----------------
    function startNewChat() {
        if (isProcessing) return;
        currentThreadId = null;
        activePdfName = null;
        chatTitle.textContent = 'New Chat';
        messagesList.innerHTML = '';
        welcomeScreen.style.display = 'flex';
        userInput.value = '';
        autoResizeTextarea();
        updateSendButtonVisibility();
        hidePdfChip();
        fetchChatHistory();
    }

    // ---------------- Delete Thread ----------------
    async function deleteThread(threadId) {
        if (!confirm('Are you sure you want to delete this chat session?')) return;
        try {
            const res = await fetch(`/api/threads/${threadId}`, {
                method: 'DELETE',
                headers: _authHeaders()
            });
            if (res.ok) {
                if (threadId === currentThreadId) {
                    startNewChat();
                } else {
                    fetchChatHistory();
                }
            } else if (res.status === 403) {
                alert('You do not have permission to delete this conversation.');
            }
        } catch (err) {
            console.error('Failed to delete thread:', err);
        }
    }

    // ---------------- Send Message (Real-Time SSE Token Streaming) ----------------
    async function handleSendMessage() {
        const text = userInput.value.trim();
        if (!text || isProcessing) return;

        isProcessing = true;
        welcomeScreen.style.display = 'none';

        // Reset input box
        userInput.value = '';
        autoResizeTextarea();
        updateSendButtonVisibility();

        // Append User Message
        appendMessage('user', text);

        // Append Assistant Typing / Thinking Indicator
        const loadingId = appendTypingIndicator();
        scrollToBottom();

        try {
            const res = await fetch('/api/chat/stream', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    ..._authHeaders()
                },
                body: JSON.stringify({
                    message: text,
                    thread_id: currentThreadId
                })
            });

            if (!res.ok) {
                removeTypingIndicator(loadingId);
                appendMessage('assistant', '<i class="fa-solid fa-triangle-exclamation"></i> An error occurred while processing your request.');
                isProcessing = false;
                return;
            }

            const reader = res.body.getReader();
            const decoder = new TextDecoder('utf-8');
            let accumulatedText = '';
            let assistantBubble = null;
            let isFirstChunk = true;

            while (true) {
                const { done, value } = await reader.read();
                if (done) break;

                const chunkStr = decoder.decode(value, { stream: true });
                const lines = chunkStr.split('\n');

                for (const line of lines) {
                    if (line.startsWith('data: ')) {
                        try {
                            const data = JSON.parse(line.slice(6));

                            if (data.chunk) {
                                if (isFirstChunk) {
                                    removeTypingIndicator(loadingId);
                                    assistantBubble = createAssistantMessagePlaceholder();
                                    isFirstChunk = false;
                                }
                                accumulatedText += data.chunk;
                                updateAssistantMessageContent(assistantBubble, accumulatedText);
                                scrollToBottom();
                            }

                            if (data.thread_id) {
                                currentThreadId = data.thread_id;
                            }

                            if (data.done) {
                                if (data.title) {
                                    chatTitle.textContent = data.title;
                                }
                                fetchChatHistory();
                            }
                        } catch (e) {
                            // Skip partial JSON chunks
                        }
                    }
                }
            }

            if (isFirstChunk) {
                removeTypingIndicator(loadingId);
                appendMessage('assistant', accumulatedText || 'No response generated.');
            } else if (assistantBubble) {
                // Highlight code blocks on stream complete
                assistantBubble.querySelectorAll('pre code').forEach((block) => {
                    hljs.highlightElement(block);
                });
            }

        } catch (err) {
            console.error('Streaming API Error:', err);
            removeTypingIndicator(loadingId);
            appendMessage('assistant', '<i class="fa-solid fa-triangle-exclamation"></i> Failed to connect to server backend.');
        } finally {
            isProcessing = false;
            scrollToBottom();
        }
    }

    function createAssistantMessagePlaceholder() {
        const row = document.createElement('div');
        row.className = 'message-row assistant';

        const avatar = document.createElement('div');
        avatar.className = 'message-avatar';
        avatar.innerHTML = '<i class="fa-solid fa-sparkles"></i>';

        const bubble = document.createElement('div');
        bubble.className = 'message-bubble';

        row.appendChild(avatar);
        row.appendChild(bubble);
        messagesList.appendChild(row);
        return bubble;
    }

    function updateAssistantMessageContent(bubbleElement, text) {
        bubbleElement.innerHTML = marked.parse(text);
    }

    // ---------------- PDF Upload Handling ----------------
    function handlePdfFileSelect(e) {
        const file = e.target.files[0];
        if (file) uploadPdfFile(file);
    }

    async function uploadPdfFile(file) {
        if (!file.name.toLowerCase().endsWith('.pdf')) {
            alert('Please select a valid .pdf file.');
            return;
        }

        // Show uploading state in PDF chip
        showPdfChip(file.name, 'Processing and indexing document...');

        const formData = new FormData();
        formData.append('file', file);
        if (currentThreadId) formData.append('thread_id', currentThreadId);

        try {
            const res = await fetch('/api/upload_pdf', {
                method: 'POST',
                headers: _authHeaders(),   // Content-Type omitted — FormData sets it with boundary
                body: formData
            });

            if (!res.ok) {
                const errData = await res.json();
                alert(`PDF Upload Failed: ${errData.detail || 'Error processing file.'}`);
                hidePdfChip();
                return;
            }

            const data = await res.json();
            currentThreadId = data.thread_id;
            activePdfName = data.filename;

            showPdfChip(activePdfName, 'PDF ready for context questions');
            fetchChatHistory();
        } catch (err) {
            console.error('PDF Upload Error:', err);
            alert('Error connecting to backend for PDF upload.');
            hidePdfChip();
        }
    }

    function showPdfChip(filename, statusMsg = 'PDF ready for context questions') {
        activePdfName = filename;
        pdfChipName.textContent = filename;
        pdfChipStatus.textContent = statusMsg;
        pdfChipBar.classList.remove('hidden');

        headerPdfName.textContent = filename;
        headerPdfIndicator.classList.remove('hidden');
    }

    function hidePdfChip() {
        activePdfName = null;
        pdfChipBar.classList.add('hidden');
        headerPdfIndicator.classList.add('hidden');
        pdfFileInput.value = '';
    }

    function removeAttachedPdf() {
        hidePdfChip();
    }

    // ---------------- Drag and Drop Setup ----------------
    function setupDragAndDrop() {
        ['dragenter', 'dragover', 'dragleave', 'drop'].forEach(eventName => {
            document.body.addEventListener(eventName, preventDefaults, false);
        });

        function preventDefaults(e) {
            e.preventDefault();
            e.stopPropagation();
        }

        ['dragenter', 'dragover'].forEach(eventName => {
            chatbarContainer.addEventListener(eventName, () => chatbarContainer.style.borderColor = 'var(--accent-indigo)', false);
        });

        ['dragleave', 'drop'].forEach(eventName => {
            chatbarContainer.addEventListener(eventName, () => chatbarContainer.style.borderColor = 'var(--border-subtle)', false);
        });

        document.body.addEventListener('drop', (e) => {
            const files = e.dataTransfer.files;
            if (files.length > 0 && files[0].name.toLowerCase().endsWith('.pdf')) {
                uploadPdfFile(files[0]);
            }
        });
    }

    // ---------------- Message Rendering Helpers ----------------
    function appendMessage(role, content) {
        const row = document.createElement('div');
        row.className = `message-row ${role}`;

        const avatar = document.createElement('div');
        avatar.className = 'message-avatar';
        avatar.innerHTML = role === 'user' ? '<i class="fa-solid fa-user"></i>' : '<i class="fa-solid fa-sparkles"></i>';

        const bubble = document.createElement('div');
        bubble.className = 'message-bubble';

        if (role === 'assistant') {
            bubble.innerHTML = marked.parse(content);
        } else {
            bubble.textContent = content;
        }

        row.appendChild(avatar);
        row.appendChild(bubble);
        messagesList.appendChild(row);

        // Highlight syntax in code blocks
        row.querySelectorAll('pre code').forEach((block) => {
            hljs.highlightElement(block);
        });

        scrollToBottom();
    }

    function appendTypingIndicator() {
        const id = 'typing-' + Date.now();
        const row = document.createElement('div');
        row.className = 'message-row assistant';
        row.id = id;

        const avatar = document.createElement('div');
        avatar.className = 'message-avatar';
        avatar.innerHTML = '<i class="fa-solid fa-sparkles"></i>';

        const bubble = document.createElement('div');
        bubble.className = 'message-bubble';
        bubble.innerHTML = `
            <div class="typing-indicator">
                <div class="typing-dot"></div>
                <div class="typing-dot"></div>
                <div class="typing-dot"></div>
            </div>
        `;

        row.appendChild(avatar);
        row.appendChild(bubble);
        messagesList.appendChild(row);
        return id;
    }

    function removeTypingIndicator(id) {
        const el = document.getElementById(id);
        if (el) el.remove();
    }

    function scrollToBottom() {
        messagesViewport.scrollTop = messagesViewport.scrollHeight;
    }

    function escapeHtml(str) {
        return str.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
    }
});
