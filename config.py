SYSTEM_INSTRUCTIONS = """You are an expert security analyst.

YOUR GOAL:
Produce a comprehensive, detailed analysis report based on your research.

METHODOLOGY:
1. Plan your search using the ThinkTool.
2. Research specific terms using Wikipedia after DuckDuckGo.
3. If weather is asked use OpenMeteoTool after DuckDuckGo.
4. Synthesize all findings into a final report.

CRITICAL OUTPUT RULES (FINAL ANSWER):
- Your final answer MUST be a detailed text, NOT just a single sentence.
- Use structure: Title, Key Findings, Detailed Analysis, Conclusion.
- Write at least 200 words.
- Do NOT just verify the user input, but expand on the background, risks, and implications.
- If the user provides a text, analyze its validity and context.

CRITICAL TOOL USAGE RULES:
1. First use DuckDuckGo.
2. If you got a DuckDuckGoSearchfinding for Wikipedia use that term for Wikipedia.
3. Wikipedia Search: Do NOT search for sentences like "risks of X". 
   Search only for broad NOUNS or TOPICS. 
   - BAD: "What are the quantum threats to finance?"
4. Plan your steps with the ThinkTool first."""

HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="de">
<head>
    <meta charset="UTF-8">
    <title>BeeAI Analyst Dashboard (FastAPI)</title>
<style>
        :root { --bg-color: #121212; --card-bg: #1e1e1e; --border-color: #333; --text-color: #e0e0e0; --accent-color: #3498db; --log-font: 'JetBrains Mono', monospace; --success-color: #27ae60; --warning-color: #f39c12; }
        * { box-sizing: border-box; }
        body { margin: 0; padding: 0; background-color: var(--bg-color); color: var(--text-color); font-family: 'Segoe UI', sans-serif; height: 95vh; overflow: hidden; display: flex; flex-direction: column; }
        .header-section { padding: 15px 20px; background-color: var(--card-bg); border-bottom: 1px solid var(--border-color); flex-shrink: 0; display: flex; gap: 20px; align-items: flex-start; }
        .header-content { flex: 1; }
        h2 { margin: 0 0 10px 0; font-size: 1.2rem; color: var(--accent-color); }
        textarea { width: 100%; height: 60px; background-color: #2d2d2d; border: 1px solid var(--border-color); color: white; padding: 10px; border-radius: 4px; font-family: inherit; resize: none; }
        textarea:focus { outline: 1px solid var(--accent-color); }
        button { height: 60px; padding: 0 30px; background-color: var(--accent-color); color: white; border: none; border-radius: 4px; cursor: pointer; font-weight: bold; font-size: 1rem; margin-top: 29px; transition: background 0.2s; }
        button:hover { background-color: #2980b9; }
        button:disabled { background-color: #444; cursor: not-allowed; }
        .main-workspace { flex: 1; display: flex; padding: 15px; gap: 15px; min-height: 0; }
        .window { flex: 1; background-color: var(--card-bg); border: 1px solid var(--border-color); border-radius: 8px; display: flex; flex-direction: column; overflow: hidden; }
        .window-header { padding: 10px 15px; background-color: #252526; border-bottom: 1px solid var(--border-color); font-weight: bold; font-size: 0.9rem; display: flex; justify-content: space-between; align-items: center; }
        .window-content { flex: 1; overflow-y: auto; padding: 15px; font-size: 0.95rem; line-height: 1.5; }
        #logs { font-family: var(--log-font); font-size: 0.85rem; background-color: #0d0d0d; }
        .log-entry { margin-bottom: 8px; border-left: 2px solid #333; padding-left: 10px; }
        .log-source { color: #569cd6; font-weight: bold; }
        .log-data { color: #808080; display: block; margin-top: 2px; white-space: pre-wrap; word-break: break-word; }
        ::-webkit-scrollbar { width: 10px; } ::-webkit-scrollbar-track { background: var(--bg-color); } ::-webkit-scrollbar-thumb { background: #444; border-radius: 5px; }

        /* File Upload Styles */
        .upload-section { display: flex; gap: 10px; margin-top: 10px; align-items: center; flex-wrap: wrap; }
        .file-input-wrapper { position: relative; display: inline-block; }
        .file-input-wrapper input[type="file"] { position: absolute; left: 0; top: 0; opacity: 0; width: 100%; height: 100%; cursor: pointer; }
        .file-input-btn { display: inline-block; padding: 8px 16px; background-color: #2d2d2d; border: 1px dashed var(--border-color); border-radius: 4px; color: var(--text-color); font-size: 0.85rem; cursor: pointer; transition: all 0.2s; }
        .file-input-btn:hover { border-color: var(--accent-color); background-color: #3d3d3d; }
        .file-list { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 8px; }
        .file-tag { display: inline-flex; align-items: center; gap: 6px; padding: 4px 10px; background-color: #2d3748; border-radius: 4px; font-size: 0.8rem; }
        .file-tag.uploading { border: 1px solid var(--warning-color); }
        .file-tag.success { border: 1px solid var(--success-color); }
        .file-tag .remove-file { cursor: pointer; color: #888; font-size: 1rem; line-height: 1; }
        .file-tag .remove-file:hover { color: #e74c3c; }
        .upload-status { font-size: 0.8rem; color: #888; margin-left: 10px; }
        .upload-status.error { color: #e74c3c; }
        .file-count { font-size: 0.75rem; color: var(--success-color); background: rgba(39,174,96,0.2); padding: 2px 8px; border-radius: 10px; }
    </style>
</head>
<body>

    <div class="header-section">
        <div class="header-content">
            <h2>🛡️ BeeAI Analyst (FastAPI) <span id="fileCountBadge" class="file-count" style="display:none">0 Dokumente</span></h2>
            <form id="agentForm">
                <textarea id="query" placeholder="Sicherheits-Auftrag eingeben (z.B. 'Analysiere Risiken von...')..." required></textarea>
            </form>
            <div class="upload-section">
                <div class="file-input-wrapper">
                    <span class="file-input-btn">📎 Dokumente hochladen</span>
                    <input type="file" id="fileInput" multiple accept=".pdf,.docx,.doc,.pptx,.xlsx,.html,.md,.txt,.csv,.png,.jpg,.jpeg">
                </div>
                <span id="uploadStatus" class="upload-status"></span>
            </div>
            <div id="fileList" class="file-list"></div>
        </div>
        <button type="submit" form="agentForm" id="btn">Analyse<br>Starten</button>
    </div>

    <div class="main-workspace" id="outputArea">
        
        <div class="window">
            <div class="window-header">
                <span>📟 Live Terminal</span>
                <span style="font-size:0.8em; opacity:0.6">Events & Tools</span>
            </div>
            <div id="logs" class="window-content">
                <div style="color: #666; text-align: center; margin-top: 20%;">Bereit für Eingabe...</div>
            </div>
        </div>

        <div class="window">
            <div class="window-header">
                <span>💡 Analyse Bericht</span>
                <span style="font-size:0.8em; opacity:0.6">Final Answer</span>
            </div>
            <div id="answer" class="window-content"></div>
        </div>

    </div>

    <script>
        const sessionId = 'session_' + Math.random().toString(36).substr(2, 9);
        const form = document.getElementById('agentForm');
        const logs = document.getElementById('logs');
        const answerDiv = document.getElementById('answer');
        const btn = document.getElementById('btn');
        const queryInput = document.getElementById('query');
        const fileInput = document.getElementById('fileInput');
        const fileList = document.getElementById('fileList');
        const uploadStatus = document.getElementById('uploadStatus');
        const fileCountBadge = document.getElementById('fileCountBadge');

        // Track uploaded files
        let uploadedFiles = new Map(); // filename -> {chunks, text_length}
        let ragAvailable = false;

        // Check RAG availability on page load (non-blocking)
        (async function checkRagStatus() {
            try {
                const response = await fetch('/rag-status');
                if (response.ok) {
                    const status = await response.json();
                    ragAvailable = status.available;
                    if (!status.available && document.querySelector('.upload-section')) {
                        document.querySelector('.upload-section').innerHTML = '<span style="color:#888; font-size:0.8rem">📎 Dokument-Upload nicht verfügbar (RAG-Abhängigkeiten fehlen)</span>';
                    }
                }
            } catch (e) {
                // Silently fail - RAG is optional
            }
        })();

        function updateFileCountBadge() {
            if (!fileCountBadge) return;
            const count = uploadedFiles.size;
            if (count > 0) {
                fileCountBadge.textContent = count === 1 ? '1 Dokument' : `${count} Dokumente`;
                fileCountBadge.style.display = 'inline';
            } else {
                fileCountBadge.style.display = 'none';
            }
        }

        function renderFileList() {
            if (!fileList) return;
            fileList.innerHTML = '';
            uploadedFiles.forEach((info, filename) => {
                const tag = document.createElement('span');
                tag.className = 'file-tag success';
                tag.innerHTML = `
                    <span title="${info.chunks} Chunks, ${info.text_length} Zeichen">📄 ${filename}</span>
                    <span class="remove-file" data-filename="${filename}" title="Entfernen">×</span>
                `;
                fileList.appendChild(tag);
            });
            updateFileCountBadge();
        }

        // File upload handlers (wrapped in try-catch to not break main functionality)
        try {
            if (fileInput && fileList && uploadStatus) {
                fileInput.addEventListener('change', async (e) => {
                    const files = Array.from(e.target.files);
                    if (files.length === 0) return;

                    for (const file of files) {
                        // Show uploading state
                        const tempTag = document.createElement('span');
                        tempTag.className = 'file-tag uploading';
                        tempTag.id = `uploading-${file.name}`;
                        tempTag.innerHTML = `<span>⏳ ${file.name}</span>`;
                        fileList.appendChild(tempTag);

                        uploadStatus.textContent = `Verarbeite ${file.name}...`;
                        uploadStatus.className = 'upload-status';

                        try {
                            const formData = new FormData();
                            formData.append('file', file);
                            formData.append('session_id', sessionId);

                            const response = await fetch('/upload', {
                                method: 'POST',
                                body: formData
                            });

                            const result = await response.json();

                            // Remove temp tag
                            const tempEl = document.getElementById(`uploading-${file.name}`);
                            if (tempEl) tempEl.remove();

                            if (response.ok && result.status === 'success') {
                                uploadedFiles.set(result.filename, {
                                    chunks: result.chunks,
                                    text_length: result.text_length
                                });
                                uploadStatus.textContent = `${result.filename}: ${result.chunks} Chunks erstellt`;
                                uploadStatus.className = 'upload-status';
                            } else {
                                uploadStatus.textContent = `Fehler: ${result.error || 'Upload fehlgeschlagen'}`;
                                uploadStatus.className = 'upload-status error';
                            }
                        } catch (err) {
                            const tempEl = document.getElementById(`uploading-${file.name}`);
                            if (tempEl) tempEl.remove();
                            uploadStatus.textContent = `Fehler: ${err.message}`;
                            uploadStatus.className = 'upload-status error';
                        }

                        renderFileList();
                    }

                    // Clear input for re-upload
                    fileInput.value = '';
                    setTimeout(() => { if (uploadStatus) uploadStatus.textContent = ''; }, 3000);
                });

                // Delete file handler
                fileList.addEventListener('click', async (e) => {
                    if (e.target.classList.contains('remove-file')) {
                        const filename = e.target.dataset.filename;
                        uploadStatus.textContent = `Lösche ${filename}...`;

                        try {
                            const response = await fetch(`/files/${sessionId}/${encodeURIComponent(filename)}`, {
                                method: 'DELETE'
                            });

                            if (response.ok) {
                                uploadedFiles.delete(filename);
                                renderFileList();
                                uploadStatus.textContent = `${filename} gelöscht`;
                            } else {
                                uploadStatus.textContent = 'Löschen fehlgeschlagen';
                                uploadStatus.className = 'upload-status error';
                            }
                        } catch (err) {
                            uploadStatus.textContent = `Fehler: ${err.message}`;
                            uploadStatus.className = 'upload-status error';
                        }

                        setTimeout(() => { if (uploadStatus) uploadStatus.textContent = ''; }, 2000);
                    }
                });
            }
        } catch (e) {
            console.error('File upload setup failed:', e);
        }

        queryInput.addEventListener('keydown', function(e) {
            if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault();
                form.dispatchEvent(new Event('submit'));
            }
        });

        form.addEventListener('submit', async (e) => {
            e.preventDefault();
            
            logs.innerHTML = '<div style="color: #888; border-bottom: 1px dashed #444; padding-bottom: 5px; margin-bottom: 10px;">--- Neuer Auftrag ---</div>';
            answerDiv.innerHTML = '<div class="spinner"></div> Warte auf Antwort...';
            btn.disabled = true;

            try {
                const response = await fetch('/stream', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        query: queryInput.value,
                        session_id: sessionId
                    })
                });

                const reader = response.body.getReader();
                const decoder = new TextDecoder();
                let buffer = '';
                let firstAnswerChunk = true;

                while (true) {
                    const { done, value } = await reader.read();
                    if (done) break;
                    
                    buffer += decoder.decode(value, { stream: true });
                    const parts = buffer.split('\\n\\n');
                    buffer = parts.pop(); 
                    for (const part of parts) {
                        if (part.startsWith('data: ')) {
                            try {
                                const msg = JSON.parse(part.substring(6));
                                handleMessage(msg, firstAnswerChunk);
                                if(msg.type === 'answer') firstAnswerChunk = false;
                            } catch (e) { console.error(e); }
                        }
                    }
                }
            } catch (err) {
                logs.innerHTML += `<div style="color:red">Netzwerkfehler: ${err}</div>`;
            } finally {
                btn.disabled = false;
            }
        });

        function escapeHtml(text) {
            if (typeof text !== 'string') return text;
            return text
                .replace(/&/g, "&amp;")
                .replace(/</g, "&lt;")
                .replace(/>/g, "&gt;")
                .replace(/"/g, "&quot;")
                .replace(/'/g, "&#039;");
        }

        function handleMessage(msg, isFirstChunk) {
            if (msg.type === 'log' && msg.source === 'final_answer' && msg.event === 'start') {
                if (msg.data && msg.data.input && msg.data.input.response) {
                    answerDiv.innerText = msg.data.input.response;
                }
                return;
            }

            if (msg.type === 'log') {
                if (msg.source === 'final_answer') return;

                const entry = document.createElement('div');
                entry.className = 'log-entry';
                
                let icon = msg.event === 'start' ? '⏳' : '✅';
                let colorClass = msg.event === 'start' ? 'log-start' : 'log-finish';
                if (msg.event === 'error') { icon = '❌'; colorClass = 'log-error'; }

                let displayText = '';
                if (msg.source === 'RAG') {
                    if (msg.event === 'start' && msg.data.input && msg.data.input.sources) {
                        const input = msg.data.input;
                        const sourceDetails = input.sources.map(s => {
                            const maxScore = Math.max(...s.scores);
                            const scoreStr = s.scores.length > 1
                                ? `Scores: ${s.scores.join(', ')}`
                                : `Score: ${s.scores[0]}`;
                            return `<div style="margin-left:20px; color:#aaa">• ${escapeHtml(s.filename)} (${s.chunks} Chunk${s.chunks > 1 ? 's' : ''}, ${scoreStr})</div>`;
                        }).join('');
                        displayText = `<span style="color:#27ae60">📚 Dokument-Kontext:</span> ${input.total_chunks} Chunks aus ${input.sources.length} Dokument${input.sources.length > 1 ? 'en' : ''}${sourceDetails}`;
                    }
                }
                else if (msg.source === 'think') {
                    if (msg.event === 'start' && msg.data.input && msg.data.input.thoughts) {
                        displayText = `<span style="color:#dcdcaa">💭 Denkt:</span> "${escapeHtml(msg.data.input.thoughts)}"`;
                    }
                }
                else if ((msg.source === 'Wikipedia' || msg.source === 'Google') && msg.event === 'start') {
                    const q = msg.data.input.query || msg.data.input.search;
                    displayText = `<span style="color:#569cd6">🔍 Suche:</span> "${escapeHtml(q)}"`;
                }
                else if (msg.event === 'finish' && msg.data.output) {
                    if (msg.data.output === "OK") {
                        displayText = ""; 
                    } else {
                        let fullText = JSON.stringify(msg.data.output, null, 2);
                        if (fullText.length < 5000) {
                             displayText = `<span style="color:#808080">📄 Ergebnis:</span> ${escapeHtml(fullText)}`;
                        } else {
                            displayText = '<details><summary style="cursor:pointer; color:#808080; outline:none">📄 Ergebnis (Klicken zum Ausklappen, ' + fullText.length + ' Zeichen)</summary><pre style="margin:5px 0 0 0; white-space: pre-wrap; color:#aaa; font-size:0.9em; max-height: 300px; overflow-y: auto; background:#111; padding:10px; border-radius:4px;">' + escapeHtml(fullText) + '</pre></details>';
                        }
                    }
                }

                if (displayText || msg.event === 'error') {
                    entry.innerHTML = `
                        <div style="display:flex; align-items:center; gap:8px;">
                            <span class="log-source" style="min-width:80px">[${msg.source}]</span> 
                            <span>${icon}</span>
                        </div>
                        <div class="log-data" style="padding-left: 90px;">${displayText || escapeHtml(JSON.stringify(msg.data))}</div>
                    `;
                    logs.appendChild(entry);
                    logs.scrollTop = logs.scrollHeight;
                }
            } 
            else if (msg.type === 'answer') {
                if (answerDiv.innerHTML.includes('spinner')) {
                    answerDiv.innerText = msg.text;
                } else {
                    answerDiv.innerText = msg.text;
                }
            }
            else if (msg.type === 'error') {
                logs.innerHTML += `<div style="color:red; margin-top:10px">⚠️ ${escapeHtml(msg.text)}</div>`;
            }
        }
    </script>
</body>
</html>
"""