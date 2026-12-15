import { useCallback, useEffect, useRef, useState, type ChangeEvent, type DragEvent, type FormEvent } from "react";

type FileItem = {
  file_id: string;
  filename: string;
  mime_type: string;
  size_bytes: number;
};

type OperationResult = {
  success: boolean;
  output_file_id?: string;
  filename?: string;
  mime_type?: string;
  size_bytes?: number;
  message?: string;
};

type Message = {
  role: "user" | "assistant";
  content: string;
  status?: "completed" | "needs_input" | "unsupported" | "failed";
  operation_results?: OperationResult[];
};

type ApiState = { files: FileItem[]; messages: Message[] };

async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, { credentials: "same-origin", ...init });
  if (!response.ok) {
    let message = `Request failed (${response.status}).`;
    try {
      const body = await response.json();
      message = body.detail ?? message;
    } catch {
      // Keep the HTTP status message when the server has no JSON body.
    }
    throw new Error(message);
  }
  return response.json() as Promise<T>;
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function extension(name: string): string {
  return name.split(".").pop()?.toUpperCase() || "FILE";
}

function App() {
  const [files, setFiles] = useState<FileItem[]>([]);
  const [messages, setMessages] = useState<Message[]>([]);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [deleting, setDeleting] = useState<Set<string>>(new Set());
  const [prompt, setPrompt] = useState("");
  const [busy, setBusy] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [error, setError] = useState("");
  const [ready, setReady] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const chatEndRef = useRef<HTMLDivElement>(null);

  const applyState = useCallback((state: ApiState) => {
    setFiles(state.files);
    setMessages(state.messages);
    setSelected((previous) => {
      if (previous.size === 0) return new Set(state.files.map((file) => file.file_id));
      return new Set([...previous].filter((id) => state.files.some((file) => file.file_id === id)));
    });
  }, []);

  useEffect(() => {
    api<ApiState>("/api/session")
      .then(applyState)
      .catch((cause: unknown) => setError(cause instanceof Error ? cause.message : "Could not connect to FilePilot."))
      .finally(() => setReady(true));
  }, [applyState]);

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages, busy]);

  const upload = async (incoming: FileList | File[]) => {
    const batch = Array.from(incoming);
    if (!batch.length) return;
    setError("");
    const form = new FormData();
    batch.forEach((file) => form.append("files", file));
    try {
      const result = await api<{ files: FileItem[]; session_files: FileItem[] }>("/api/files", {
        method: "POST",
        body: form,
      });
      setFiles(result.session_files);
      setSelected((previous) => new Set([...previous, ...result.files.map((file) => file.file_id)]));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Upload failed.");
    }
  };

  const onFileChange = (event: ChangeEvent<HTMLInputElement>) => {
    if (event.target.files) void upload(event.target.files);
    event.target.value = "";
  };

  const onDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    setDragging(false);
    void upload(event.dataTransfer.files);
  };

  const onSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const message = prompt.trim();
    if (!message || busy || !ready) return;
    setError("");
    setPrompt("");
    setMessages((previous) => [...previous, { role: "user", content: message }]);
    setBusy(true);
    try {
      const result = await api<ApiState & { status: Message["status"]; message: string; operation_results: OperationResult[] }>("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message, file_ids: [...selected] }),
      });
      applyState(result);
    } catch (cause) {
      const details = cause instanceof Error ? cause.message : "Something went wrong.";
      setMessages((previous) => [...previous, { role: "assistant", content: details, status: "failed" }]);
    } finally {
      setBusy(false);
    }
  };

  const clearChat = async () => {
    if (busy || !ready || messages.length === 0) return;
    setError("");
    try {
      const state = await api<ApiState>("/api/chat", { method: "DELETE" });
      setMessages(state.messages);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not clear the chat.");
    }
  };

  const toggleFile = (fileId: string) => {
    setSelected((previous) => {
      const next = new Set(previous);
      if (next.has(fileId)) next.delete(fileId);
      else next.add(fileId);
      return next;
    });
  };

  const deleteFile = async (file: FileItem) => {
    if (busy || deleting.has(file.file_id)) return;
    setError("");
    setDeleting((previous) => new Set(previous).add(file.file_id));
    try {
      const result = await api<{ files: FileItem[] }>(`/api/files/${file.file_id}`, { method: "DELETE" });
      setFiles(result.files);
      setSelected((previous) => {
        const next = new Set(previous);
        next.delete(file.file_id);
        return next;
      });
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : `Could not delete ${file.filename}.`);
    } finally {
      setDeleting((previous) => {
        const next = new Set(previous);
        next.delete(file.file_id);
        return next;
      });
    }
  };

  return (
    <div className="app-shell">
      <header className="topbar">
        <a className="brand" href="/" aria-label="FilePilot home">
          <span className="brand-mark"><PilotMark /></span>
          <span>filepilot</span>
        </a>
        <div className="topbar-right">
          <span className="privacy-label"><span className="status-dot" /> Private workspace</span>
          <span className="avatar">FP</span>
        </div>
      </header>

      <main className="workspace">
        <aside className="sidebar">
          <div className="sidebar-heading">
            <div>
              <p className="eyebrow">YOUR WORKSPACE</p>
              <h1>Files</h1>
            </div>
            <button className="icon-button add-button" onClick={() => inputRef.current?.click()} aria-label="Add files"><PlusIcon /></button>
          </div>

          <div
            className={`dropzone ${dragging ? "is-dragging" : ""}`}
            onClick={() => inputRef.current?.click()}
            onDragOver={(event) => { event.preventDefault(); setDragging(true); }}
            onDragLeave={() => setDragging(false)}
            onDrop={onDrop}
            role="button"
            tabIndex={0}
            onKeyDown={(event) => { if (event.key === "Enter" || event.key === " ") inputRef.current?.click(); }}
          >
            <span className="upload-icon"><UploadIcon /></span>
            <strong>Drop files here</strong>
            <span>or <span className="browse-link">browse files</span></span>
            <small>PNG, JPG, WebP, PDF, CSV, JSON, TXT · up to 25 MB</small>
          </div>
          <input ref={inputRef} type="file" multiple hidden accept=".png,.jpg,.jpeg,.webp,.pdf,.csv,.json,.txt" onChange={onFileChange} />

          <div className="files-heading">
            <span>Uploaded files</span>
            <span className="file-count">{files.length}</span>
          </div>

          <div className="file-list">
            {files.length === 0 ? (
              <div className="empty-files"><FileIcon /><span>Your files will appear here</span></div>
            ) : files.map((file) => (
              <div className={`file-row ${selected.has(file.file_id) ? "is-selected" : ""}`} key={file.file_id}>
                <input type="checkbox" checked={selected.has(file.file_id)} onChange={() => toggleFile(file.file_id)} aria-label={`Use ${file.filename}`} />
                <span className={`file-type ${file.mime_type.startsWith("image/") ? "image-type" : file.mime_type === "application/pdf" ? "pdf-type" : "data-type"}`}>{extension(file.filename).slice(0, 4)}</span>
                <span className="file-details"><strong title={file.filename}>{file.filename}</strong><small>{formatBytes(file.size_bytes)}</small></span>
                <a className="download-mini" href={`/api/files/${file.file_id}/download`} title={`Download ${file.filename}`} aria-label={`Download ${file.filename}`}><DownloadIcon /></a>
                <button className="delete-file-button" type="button" title={`Delete ${file.filename}`} aria-label={`Delete ${file.filename}`} disabled={busy || deleting.has(file.file_id)} onClick={(event) => { event.preventDefault(); event.stopPropagation(); void deleteFile(file); }}><TrashIcon /></button>
              </div>
            ))}
          </div>

          <div className="sidebar-bottom">
            <div className="secure-note"><LockIcon /><span>Files are private to this session and expire after 24 hours.</span></div>
            <div className="sidebar-footer"><span>FILEPILOT WORKSPACE</span><span>v0.1</span></div>
          </div>
        </aside>

        <section className="chat-panel" aria-label="FilePilot assistant">
          <div className="chat-heading">
            <div className="assistant-orb"><PilotMark /></div>
            <div><h2>File assistant</h2><p>Ask for a file task, get it done.</p></div>
            <button className="clear-chat-button" onClick={() => void clearChat()} disabled={!ready || busy || messages.length === 0} aria-label="Clear chat" title="Clear chat">
              <TrashIcon /><span>Clear chat</span>
            </button>
            <span className="model-pill"><span /> Gemini</span>
          </div>

          <div className="conversation" aria-live="polite">
            {messages.length === 0 && (
              <div className="welcome-block">
                <div className="welcome-icon"><PilotMark /></div>
                <p className="eyebrow">A LITTLE HELP WITH YOUR FILES</p>
                <h3>What would you like<br />to do today?</h3>
                <p className="welcome-copy">Upload a file, then describe what you need in your own words.</p>
                <div className="suggestion-grid">
                  {[
                    { icon: "↗", label: "Convert an image", prompt: "Convert this image to WebP" },
                    { icon: "▤", label: "Format JSON", prompt: "Format this JSON file with indentation" },
                    { icon: "⊞", label: "Merge PDFs", prompt: "Merge the selected PDFs in order" },
                    { icon: "⌁", label: "Resize a photo", prompt: "Resize this image" },
                  ].map((item) => (
                    <button className="suggestion" key={item.label} onClick={() => { setPrompt(item.prompt); document.querySelector<HTMLTextAreaElement>(".message-input")?.focus(); }}>
                      <span>{item.icon}</span>{item.label}<ArrowIcon />
                    </button>
                  ))}
                </div>
              </div>
            )}
            {messages.map((message, index) => (
              <div className={`message-row ${message.role}`} key={`${message.role}-${index}`}>
                {message.role === "assistant" && <span className="message-avatar"><PilotMark /></span>}
                <div className="message-content">
                  <span className="message-author">{message.role === "user" ? "You" : "FilePilot"}</span>
                  <div className={`message-bubble ${message.status === "failed" ? "message-error" : ""}`}>{message.content}</div>
                  {message.operation_results?.filter((result) => result.success && result.output_file_id).map((result) => (
                    <ResultCard key={result.output_file_id} result={result} />
                  ))}
                </div>
              </div>
            ))}
            {busy && (
              <div className="message-row assistant">
                <span className="message-avatar"><PilotMark /></span>
                <div className="message-content"><span className="message-author">FilePilot</span><div className="message-bubble typing"><span /><span /><span /> <em>Working on it…</em></div></div>
              </div>
            )}
            <div ref={chatEndRef} />
          </div>

          <div className="composer-area">
            {error && <div className="error-banner" role="alert"><span>{error}</span><button onClick={() => setError("")} aria-label="Dismiss error">×</button></div>}
            {selected.size > 0 && <div className="selection-note"><PaperclipIcon /> {selected.size} file{selected.size === 1 ? "" : "s"} attached</div>}
            <form className="composer" onSubmit={onSubmit}>
              <textarea
                className="message-input"
                value={prompt}
                onChange={(event) => setPrompt(event.target.value)}
                onKeyDown={(event) => { if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); event.currentTarget.form?.requestSubmit(); } }}
                placeholder="Tell me what you’d like to do with your files…"
                rows={1}
                maxLength={10_000}
                aria-label="Message FilePilot"
              />
              <button className="send-button" type="submit" disabled={!prompt.trim() || busy || !ready} aria-label="Send message"><ArrowUpIcon /></button>
            </form>
            <div className="composer-footnote"><span>FilePilot can make mistakes. Check important results.</span><span>Enter to send · Shift + Enter for new line</span></div>
          </div>
        </section>
      </main>
    </div>
  );
}

function ResultCard({ result }: { result: OperationResult }) {
  const id = result.output_file_id!;
  const image = result.mime_type?.startsWith("image/");
  return (
    <div className="result-card">
      {image ? <img className="result-preview" src={`/api/files/${id}/preview`} alt={`Preview of ${result.filename}`} /> : <span className="result-file-icon"><FileIcon /></span>}
      <span className="result-info"><strong>{result.filename || "Processed file"}</strong><small>{result.mime_type || "File"} · {formatBytes(result.size_bytes || 0)}</small></span>
      <a className="result-download" href={`/api/files/${id}/download`} download aria-label={`Download ${result.filename}`}><DownloadIcon /><span>Download</span></a>
    </div>
  );
}

function PilotMark() { return <svg viewBox="0 0 32 32" fill="none" aria-hidden="true"><path d="M16 3 28 9.5v13L16 29 4 22.5v-13L16 3Z" stroke="currentColor" strokeWidth="2"/><path d="m12 20 4-10 4 10-4-2-4 2Z" fill="currentColor"/><circle cx="16" cy="16" r="1.4" fill="white"/></svg>; }
function PlusIcon() { return <svg viewBox="0 0 20 20" fill="none" aria-hidden="true"><path d="M10 4v12M4 10h12" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round"/></svg>; }
function UploadIcon() { return <svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M12 16V4m0 0L7.5 8.5M12 4l4.5 4.5M5 15v3.5A1.5 1.5 0 0 0 6.5 20h11a1.5 1.5 0 0 0 1.5-1.5V15" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round"/></svg>; }
function DownloadIcon() { return <svg viewBox="0 0 20 20" fill="none" aria-hidden="true"><path d="M10 3v9m0 0 3.5-3.5M10 12 6.5 8.5M4 13v3a1 1 0 0 0 1 1h10a1 1 0 0 0 1-1v-3" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round"/></svg>; }
function FileIcon() { return <svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M7 3.75h6.5l4.75 4.75v11.75H7a1.75 1.75 0 0 1-1.75-1.75V5.5A1.75 1.75 0 0 1 7 3.75Z" stroke="currentColor" strokeWidth="1.5" strokeLinejoin="round"/><path d="M13.25 4v4.75H18M8.5 13h5.75M8.5 16h5.75" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round"/></svg>; }
function LockIcon() { return <svg viewBox="0 0 18 18" fill="none" aria-hidden="true"><rect x="3.5" y="7.5" width="11" height="8" rx="2" stroke="currentColor" strokeWidth="1.4"/><path d="M6 7.5V5a3 3 0 1 1 6 0v2.5" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round"/></svg>; }
function TrashIcon() { return <svg viewBox="0 0 20 20" fill="none" aria-hidden="true"><path d="M4.5 6h11m-9.5 0 .6 10h7.8l.6-10M8 6V4.5h4V6m-3.5 3v4m3-4v4" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round"/></svg>; }
function ArrowIcon() { return <svg viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M3 8h9m-4-4 4 4-4 4" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round"/></svg>; }
function ArrowUpIcon() { return <svg viewBox="0 0 20 20" fill="none" aria-hidden="true"><path d="M10 15V5m0 0L6 9m4-4 4 4" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"/></svg>; }
function PaperclipIcon() { return <svg viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="m6 8.5 3.8-3.8a2 2 0 0 1 2.8 2.8l-5.2 5.2a3.5 3.5 0 0 1-5-5l5.2-5.2" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round"/></svg>; }

export default App;
