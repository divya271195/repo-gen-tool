import { useState, useRef, useEffect } from "react";

const API = import.meta.env.VITE_API_URL || "http://localhost:8000";

// ─── Tiny design tokens ───────────────────────────────────────────────────────
const PURPLE = "#534AB7";
const PURPLE_DARK = "#3C3489";
const PURPLE_LIGHT = "#EEEDFE";
const GREEN = "#1D9E75";
const AMBER = "#BA7517";

// ─── Guideline presets (synced with backend/guidelines/) ─────────────────────
const PRESETS = [
  { name: "pyspark_delta",  label: "PySpark + Delta",   sub: "Medallion · SCD2 · pytest" },
  { name: "dbt_snowflake",  label: "dbt + Snowflake",   sub: "Models · tests · docs" },
  { name: "custom",         label: "Custom",             sub: "Your own guideline.md" },
];

const ARCH_OPTIONS     = ["Medallion (Bronze/Silver/Gold)", "Lambda", "Kappa"];
const DIALECT_OPTIONS  = ["Spark SQL", "Snowflake", "BigQuery", "PostgreSQL"];
const TEST_OPTIONS     = ["pytest", "unittest", "great_expectations"];
const DETECT_OPTIONS   = ["MD5 hash", "Timestamp-based", "Full diff"];

// ─── Helpers ──────────────────────────────────────────────────────────────────
function useLocalStorage(key, initial) {
  const [val, setVal] = useState(() => {
    try { return JSON.parse(localStorage.getItem(key)) ?? initial; }
    catch { return initial; }
  });
  const set = (v) => { setVal(v); localStorage.setItem(key, JSON.stringify(v)); };
  return [val, set];
}

// ─── Components ───────────────────────────────────────────────────────────────

function NavItem({ label, active, onClick }) {
  return (
    <div
      onClick={onClick}
      style={{
        padding: "8px 10px", borderRadius: 8, fontSize: 13, cursor: "pointer",
        color: active ? "#1a1a1a" : "#666",
        background: active ? "#fff" : "transparent",
        fontWeight: active ? 500 : 400,
        display: "flex", alignItems: "center", gap: 8,
        border: active ? "0.5px solid #e0ddd5" : "0.5px solid transparent",
      }}
    >
      <div style={{
        width: 6, height: 6, borderRadius: "50%",
        background: active ? PURPLE : "#ccc", flexShrink: 0,
      }} />
      {label}
    </div>
  );
}

function Badge({ children, variant = "neutral" }) {
  const styles = {
    required: { background: "#FCEBEB", color: "#A32D2D" },
    optional: { background: "#f5f5f0", color: "#888", border: "0.5px solid #e0ddd5" },
    neutral:  { background: "#f5f5f0", color: "#555" },
  };
  return (
    <span style={{
      fontSize: 10, padding: "2px 6px", borderRadius: 4, fontWeight: 500,
      ...styles[variant],
    }}>
      {children}
    </span>
  );
}

function SectionLabel({ children, badge }) {
  return (
    <div style={{ fontSize: 12, fontWeight: 500, color: "#555", marginBottom: 8, display: "flex", alignItems: "center", gap: 6 }}>
      {children}
      {badge && <Badge variant={badge}>{badge}</Badge>}
    </div>
  );
}

function Input({ value, onChange, placeholder, style = {} }) {
  return (
    <input
      value={value}
      onChange={(e) => onChange(e.target.value)}
      placeholder={placeholder}
      style={{
        padding: "8px 12px", border: "0.5px solid #ccc", borderRadius: 8,
        fontSize: 13, background: "#fff", color: "#1a1a1a", outline: "none",
        width: "100%", boxSizing: "border-box", fontFamily: "inherit",
        ...style,
      }}
      onFocus={(e) => e.target.style.borderColor = PURPLE}
      onBlur={(e) => e.target.style.borderColor = "#ccc"}
    />
  );
}

function Select({ value, onChange, options }) {
  return (
    <select
      value={value}
      onChange={(e) => onChange(e.target.value)}
      style={{
        padding: "6px 10px", border: "0.5px solid #ccc", borderRadius: 8,
        fontSize: 12, background: "#fff", color: "#1a1a1a", outline: "none",
        width: "100%", fontFamily: "inherit",
      }}
    >
      {options.map((o) => <option key={o}>{o}</option>)}
    </select>
  );
}

function Btn({ children, onClick, disabled, variant = "primary", style = {} }) {
  const variants = {
    primary: { background: PURPLE, color: "#fff", border: "none" },
    success: { background: GREEN,  color: "#fff", border: "none" },
    ghost:   { background: "transparent", color: PURPLE, border: `0.5px solid ${PURPLE}` },
  };
  return (
    <button
      onClick={onClick}
      disabled={disabled}
      style={{
        padding: "9px 18px", borderRadius: 8, fontSize: 13, fontWeight: 500,
        cursor: disabled ? "default" : "pointer", fontFamily: "inherit",
        opacity: disabled ? 0.5 : 1, display: "inline-flex", alignItems: "center", gap: 6,
        transition: "background .15s",
        ...variants[variant],
        ...style,
      }}
    >
      {children}
    </button>
  );
}

// ─── Step indicator (progress) ────────────────────────────────────────────────
const STEPS = [
  { key: "fetching",   label: "Fetching Confluence pages" },
  { key: "building",   label: "Building context + prompt" },
  { key: "generating", label: "Claude generating files" },
  { key: "writing",    label: "Writing repo to disk" },
];

function StepRow({ step, currentStep, done }) {
  const idx = STEPS.findIndex((s) => s.key === step.key);
  const currentIdx = STEPS.findIndex((s) => s.key === currentStep);
  const isActive = idx === currentIdx;
  const isDone   = idx < currentIdx || done;

  return (
    <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 10 }}>
      <div style={{
        width: 22, height: 22, borderRadius: "50%", flexShrink: 0,
        display: "flex", alignItems: "center", justifyContent: "center",
        fontSize: 11, fontWeight: 500,
        background: isDone ? GREEN : isActive ? PURPLE : "#f0eeea",
        color: isDone || isActive ? "#fff" : "#999",
        border: `0.5px solid ${isDone ? GREEN : isActive ? PURPLE : "#ddd"}`,
      }}>
        {isDone ? "✓" : idx + 1}
      </div>
      <span style={{ fontSize: 13, color: isDone ? "#888" : isActive ? "#1a1a1a" : "#aaa", fontWeight: isActive ? 500 : 400 }}>
        {step.label}
      </span>
    </div>
  );
}

// ─── File tree display ────────────────────────────────────────────────────────
function FileTree({ files }) {
  if (!files?.length) return null;
  return (
    <div style={{
      fontFamily: "monospace", fontSize: 12, background: "#f8f7f4",
      border: "0.5px solid #e0ddd5", borderRadius: 8, padding: "12px 14px",
      lineHeight: 1.9, color: "#555", maxHeight: 240, overflowY: "auto",
    }}>
      {files.map((f) => (
        <div key={f.path}>
          <span style={{ color: GREEN, marginRight: 6 }}>+</span>
          <span style={{ color: "#1a1a1a" }}>{f.path}</span>
          <span style={{ color: "#aaa", marginLeft: 8 }}>{(f.size / 1024).toFixed(1)}kb</span>
        </div>
      ))}
    </div>
  );
}

// ─── Generate page ────────────────────────────────────────────────────────────
function GeneratePage({ onJobDone }) {
  const [urls, setUrls] = useState([""]);
  const [guideline, setGuideline] = useState("pyspark_delta");
  const [arch, setArch] = useState(ARCH_OPTIONS[0]);
  const [dialect, setDialect] = useState(DIALECT_OPTIONS[0]);
  const [testFw, setTestFw] = useState(TEST_OPTIONS[0]);
  const [changeDetect, setChangeDetect] = useState(DETECT_OPTIONS[0]);
  const [outputDir, setOutputDir] = useState("~/projects/");
  const [phase, setPhase] = useState("idle");   // idle | running | done | error
  const [currentStep, setCurrentStep] = useState(null);
  const [resultFiles, setResultFiles] = useState([]);
  const [errMsg, setErrMsg] = useState("");
  const [statusMsg, setStatusMsg] = useState("");
  const esRef = useRef(null);

  const startGenerate = async () => {
    const validUrls = urls.filter((u) => u.trim());
    if (!validUrls.length) return alert("Add at least one Confluence URL.");
    if (!outputDir.trim()) return alert("Enter an output directory.");

    setPhase("running");
    setCurrentStep("fetching");

    try {
      const res = await fetch(`${API}/api/generate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          urls: validUrls, guideline, output_dir: outputDir,
          overrides: { architecture: arch, sql_dialect: dialect, test_framework: testFw, change_detection: changeDetect },
        }),
      });
      if (!res.ok) throw new Error(await res.text());
      const { job_id, stream_url } = await res.json();

      // Connect to SSE stream
      const es = new EventSource(`${API}${stream_url}`);
      esRef.current = es;

      es.onmessage = (e) => {
        const data = JSON.parse(e.data);
        if (data.type === "status") {
          setCurrentStep(data.step);
          setStatusMsg(data.message);
        } else if (data.type === "done") {
          setResultFiles(data.files || []);
          setPhase("done");
          onJobDone({ job_id, file_count: data.file_count, output_dir: data.output_dir });
          es.close();
        } else if (data.type === "error") {
          setErrMsg(data.message);
          setPhase("error");
          es.close();
        }
      };
      es.onerror = () => {
        setErrMsg("Connection to server lost.");
        setPhase("error");
        es.close();
      };
    } catch (e) {
      setErrMsg(String(e));
      setPhase("error");
    }
  };

  const reset = () => {
    esRef.current?.close();
    setPhase("idle"); setCurrentStep(null); setResultFiles([]);
    setErrMsg(""); setStatusMsg("");
  };

  return (
    <div>
      <div style={{ marginBottom: 24 }}>
        <h2 style={{ fontSize: 18, fontWeight: 500, marginBottom: 4 }}>Generate a new repo</h2>
        <p style={{ fontSize: 13, color: "#777" }}>Paste Confluence URLs, pick a guideline, and let Claude build the repo.</p>
      </div>

      {(phase === "running" || phase === "done" || phase === "error") ? (
        <div>
          {/* Progress bar */}
          <div style={{ height: 3, background: "#eee", borderRadius: 2, marginBottom: 20, overflow: "hidden" }}>
            <div style={{
              height: "100%", borderRadius: 2,
              background: phase === "error" ? "#E24B4A" : PURPLE,
              width: phase === "done" ? "100%" : phase === "error" ? "100%" :
                ({ fetching: "20%", building: "45%", generating: "70%", writing: "90%" }[currentStep] || "5%"),
              transition: "width .4s ease",
            }} />
          </div>

          {STEPS.map((s) => (
            <StepRow key={s.key} step={s} currentStep={currentStep} done={phase === "done"} />
          ))}

          {statusMsg && (
            <div style={{ fontSize: 12, color: "#888", marginTop: 8, marginLeft: 32 }}>{statusMsg}</div>
          )}

          {phase === "done" && (
            <div style={{ marginTop: 20 }}>
              <div style={{ fontSize: 13, fontWeight: 500, color: GREEN, marginBottom: 10 }}>
                {resultFiles.length} files generated successfully
              </div>
              <FileTree files={resultFiles} />
              <Btn variant="success" onClick={reset} style={{ marginTop: 14 }}>Generate another</Btn>
            </div>
          )}

          {phase === "error" && (
            <div style={{ marginTop: 16 }}>
              <div style={{ fontSize: 13, color: "#E24B4A", marginBottom: 10 }}>Error: {errMsg}</div>
              <Btn variant="ghost" onClick={reset}>Try again</Btn>
            </div>
          )}
        </div>
      ) : (
        <div>
          {/* URL inputs */}
          <div style={{ marginBottom: 20 }}>
            <SectionLabel badge="required">Confluence URLs</SectionLabel>
            {urls.map((url, i) => (
              <div key={i} style={{ display: "flex", gap: 8, marginBottom: 8 }}>
                <Input
                  value={url}
                  onChange={(v) => { const u = [...urls]; u[i] = v; setUrls(u); }}
                  placeholder="https://your-org.atlassian.net/wiki/spaces/..."
                />
                <button
                  onClick={() => setUrls(urls.filter((_, j) => j !== i))}
                  disabled={urls.length <= 1}
                  style={{ width: 32, height: 36, border: "0.5px solid #ccc", borderRadius: 8, background: "#fff", cursor: "pointer", fontSize: 16, color: "#888", flexShrink: 0 }}
                >×</button>
              </div>
            ))}
            <div
              onClick={() => setUrls([...urls, ""])}
              style={{ fontSize: 12, color: PURPLE, cursor: "pointer", display: "inline-flex", alignItems: "center", gap: 4 }}
            >
              + Add URL
            </div>
          </div>

          {/* Guideline preset */}
          <div style={{ marginBottom: 20 }}>
            <SectionLabel badge="required">Guideline preset</SectionLabel>
            <div style={{ display: "flex", gap: 8 }}>
              {PRESETS.map((p) => (
                <div
                  key={p.name}
                  onClick={() => setGuideline(p.name)}
                  style={{
                    flex: 1, padding: "12px 14px", borderRadius: 8, cursor: "pointer",
                    border: `${guideline === p.name ? "1.5px" : "0.5px"} solid ${guideline === p.name ? PURPLE : "#ddd"}`,
                    background: guideline === p.name ? PURPLE_LIGHT : "#fff",
                    transition: "border-color .15s",
                  }}
                >
                  <div style={{ fontSize: 13, fontWeight: 500, color: guideline === p.name ? PURPLE_DARK : "#1a1a1a" }}>{p.label}</div>
                  <div style={{ fontSize: 11, color: guideline === p.name ? PURPLE : "#aaa", marginTop: 2 }}>{p.sub}</div>
                </div>
              ))}
            </div>
          </div>

          {/* Overrides */}
          <div style={{ marginBottom: 20 }}>
            <SectionLabel badge="optional">Overrides</SectionLabel>
            <div style={{ background: "#f8f7f4", borderRadius: 8, padding: 14, display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10 }}>
              {[
                ["Architecture", arch, setArch, ARCH_OPTIONS],
                ["SQL dialect", dialect, setDialect, DIALECT_OPTIONS],
                ["Test framework", testFw, setTestFw, TEST_OPTIONS],
                ["Change detection", changeDetect, setChangeDetect, DETECT_OPTIONS],
              ].map(([label, val, setVal, opts]) => (
                <div key={label}>
                  <div style={{ fontSize: 11, color: "#777", marginBottom: 4 }}>{label}</div>
                  <Select value={val} onChange={setVal} options={opts} />
                </div>
              ))}
            </div>
          </div>

          {/* Output dir */}
          <div style={{ marginBottom: 24 }}>
            <SectionLabel badge="required">Output directory</SectionLabel>
            <Input value={outputDir} onChange={setOutputDir} placeholder="~/projects/my_pipeline" />
          </div>

          {/* Footer */}
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", paddingTop: 16, borderTop: "0.5px solid #e8e5df" }}>
            <span style={{ fontSize: 12, color: "#aaa" }}>Ready to generate</span>
            <Btn onClick={startGenerate}>
              <svg width="12" height="12" viewBox="0 0 16 16" fill="none"><path d="M3 8h10M8 3l5 5-5 5" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round"/></svg>
              Generate repo
            </Btn>
          </div>
        </div>
      )}
    </div>
  );
}

// ─── Guideline page ───────────────────────────────────────────────────────────
function GuidelinePage() {
  const [guidelines, setGuidelines] = useState([]);
  const [selected, setSelected] = useState("pyspark_delta");
  const [content, setContent] = useState("");

  useEffect(() => {
    fetch(`${API}/api/guidelines`)
      .then((r) => r.json())
      .then((data) => { setGuidelines(data); })
      .catch(() => {});
  }, []);

  return (
    <div>
      <div style={{ marginBottom: 20 }}>
        <h2 style={{ fontSize: 18, fontWeight: 500, marginBottom: 4 }}>guideline.md</h2>
        <p style={{ fontSize: 13, color: "#777" }}>This file is injected as the system prompt for every repo generation run. Edit it to change how Claude builds repos.</p>
      </div>

      <div style={{ display: "flex", gap: 8, marginBottom: 16 }}>
        {guidelines.map((g) => (
          <div
            key={g.name}
            onClick={() => setSelected(g.name)}
            style={{
              padding: "6px 12px", borderRadius: 6, fontSize: 12, cursor: "pointer",
              border: `0.5px solid ${selected === g.name ? PURPLE : "#ddd"}`,
              background: selected === g.name ? PURPLE_LIGHT : "#fff",
              color: selected === g.name ? PURPLE_DARK : "#555",
              fontWeight: selected === g.name ? 500 : 400,
            }}
          >
            {g.name}
          </div>
        ))}
      </div>

      <div style={{
        fontFamily: "monospace", fontSize: 12, background: "#f8f7f4",
        border: "0.5px solid #e0ddd5", borderRadius: 8, padding: "16px",
        lineHeight: 1.85, color: "#555", whiteSpace: "pre-wrap",
        maxHeight: 380, overflowY: "auto",
      }}>
        {`# ${selected} guideline\n\nLoaded from: backend/guidelines/${selected}.md\n\nTo customise:\n  1. Edit the .md file directly\n  2. Or set CUSTOM_GUIDELINE_PATH in .env\n  3. Restart the backend\n\nThe full content is injected verbatim as Claude's system prompt.`}
      </div>

      <div style={{ marginTop: 14, display: "flex", gap: 8 }}>
        <Btn variant="ghost" onClick={() => alert(`Edit backend/guidelines/${selected}.md in your editor.`)}>
          Edit in editor
        </Btn>
        <Btn variant="ghost" onClick={() => alert("Upload custom guideline via CUSTOM_GUIDELINE_PATH in .env")}>
          Upload custom
        </Btn>
      </div>
    </div>
  );
}

// ─── History page ─────────────────────────────────────────────────────────────
function HistoryPage({ jobs }) {
  if (!jobs.length) {
    return (
      <div>
        <div style={{ marginBottom: 20 }}>
          <h2 style={{ fontSize: 18, fontWeight: 500, marginBottom: 4 }}>History</h2>
        </div>
        <div style={{ fontSize: 13, color: "#aaa" }}>No repos generated yet.</div>
      </div>
    );
  }

  return (
    <div>
      <div style={{ marginBottom: 20 }}>
        <h2 style={{ fontSize: 18, fontWeight: 500, marginBottom: 4 }}>History</h2>
        <p style={{ fontSize: 13, color: "#777" }}>Previously generated repos in this session.</p>
      </div>
      <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        {jobs.map((j) => (
          <div key={j.job_id} style={{
            padding: "12px 16px", border: "0.5px solid #e0ddd5", borderRadius: 10,
            display: "flex", justifyContent: "space-between", alignItems: "center",
            background: "#fff",
          }}>
            <div>
              <div style={{ fontSize: 13, fontWeight: 500 }}>{j.output_dir?.split("/").pop() || j.job_id}</div>
              <div style={{ fontSize: 11, color: "#aaa", marginTop: 2 }}>
                {j.file_count} files · {j.guideline}
              </div>
            </div>
            <div style={{
              fontSize: 11, padding: "3px 8px", borderRadius: 4, fontWeight: 500,
              background: j.status === "done" ? "#EAF3DE" : "#FCEBEB",
              color: j.status === "done" ? "#3B6D11" : "#A32D2D",
            }}>
              {j.status}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

// ─── Root App ─────────────────────────────────────────────────────────────────
export default function App() {
  const [page, setPage] = useState("generate");
  const [jobs, setJobs] = useLocalStorage("repo_gen_jobs", []);
  const [mcpOk, setMcpOk] = useState(null);

  useEffect(() => {
    fetch(`${API}/api/health`)
      .then((r) => r.json())
      .then((d) => setMcpOk(d.mcp_connected))
      .catch(() => setMcpOk(false));
  }, []);

  const handleJobDone = (job) => {
    setJobs([job, ...jobs]);
    setTimeout(() => setPage("history"), 1200);
  };

  return (
    <div style={{ fontFamily: "'DM Sans', system-ui, sans-serif", color: "#1a1a1a", lineHeight: 1.6 }}>
      <link href="https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500&display=swap" rel="stylesheet" />

      <div style={{
        display: "grid", gridTemplateColumns: "240px 1fr",
        minHeight: "100vh", background: "#faf9f6",
      }}>
        {/* Sidebar */}
        <div style={{
          background: "#f2f0ea", borderRight: "0.5px solid #e0ddd5",
          padding: "20px 14px", display: "flex", flexDirection: "column", gap: 4,
        }}>
          {/* Logo */}
          <div style={{ padding: "4px 10px 16px", borderBottom: "0.5px solid #e0ddd5", marginBottom: 8 }}>
            <div style={{ fontSize: 13, fontWeight: 500, color: "#1a1a1a" }}>repo-gen</div>
            <div style={{ fontSize: 11, color: "#aaa" }}>AI repo generator</div>
          </div>

          <div style={{ fontSize: 10, fontWeight: 500, color: "#bbb", textTransform: "uppercase", letterSpacing: ".06em", padding: "6px 10px 4px" }}>
            Workspace
          </div>

          {[
            { id: "generate",   label: "Generate repo" },
            { id: "guidelines", label: "guideline.md" },
            { id: "history",    label: `History${jobs.length ? ` (${jobs.length})` : ""}` },
          ].map((n) => (
            <NavItem key={n.id} label={n.label} active={page === n.id} onClick={() => setPage(n.id)} />
          ))}

          <div style={{ flex: 1 }} />

          {/* MCP status */}
          <div style={{ padding: "10px", borderTop: "0.5px solid #e0ddd5" }}>
            <div style={{ fontSize: 11, color: "#aaa", marginBottom: 5 }}>MCP server</div>
            <div style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12 }}>
              <div style={{
                width: 7, height: 7, borderRadius: "50%",
                background: mcpOk === null ? AMBER : mcpOk ? GREEN : "#E24B4A",
              }} />
              <span style={{ color: "#666" }}>
                {mcpOk === null ? "checking..." : mcpOk ? "Confluence connected" : "Not connected"}
              </span>
            </div>
          </div>
        </div>

        {/* Main content */}
        <div style={{ padding: "32px 36px", maxWidth: 720 }}>
          {page === "generate"   && <GeneratePage onJobDone={handleJobDone} />}
          {page === "guidelines" && <GuidelinePage />}
          {page === "history"    && <HistoryPage jobs={jobs} />}
        </div>
      </div>
    </div>
  );
}
