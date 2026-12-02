import React, { useEffect, useRef, useState } from 'react';
import { documentationUrl, request } from './api.js';
import ReviewResults from './ReviewResults.jsx';

function Icon({ name, size = 20 }) {
  const paths = {
    shield: <><path d="m12 3 8 3v6c0 4-5 7-8 9-3-2-8-5-8-9V6z"/><path d="m8 12 3 3 5-6"/></>,
    grid: <><rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/></>,
    book: <><path d="M12 5v16M3 4c4-1 6 0 9 1 3-1 5-2 9-1v15c-4-1-6 0-9 1-3-1-5-2-9-1z"/></>,
    arrow: <path d="M5 12h14m-6-6 6 6-6 6"/>,
    sun: <><circle cx="12" cy="12" r="4"/><path d="M12 1v2m0 18v2M1 12h2m18 0h2M4 4l2 2m12 12 2 2M4 20l2-2M18 6l2-2"/></>,
    moon: <path d="M20 14A9 9 0 0 1 10 4a9 9 0 1 0 10 10Z"/>,
    spark: <><path d="m12 3 2.5 6.5L21 12l-6.5 2.5L12 21l-2.5-6.5L3 12l6.5-2.5z"/><path d="m20 2 .5 1.5L22 4l-1.5.5L20 6l-.5-1.5L18 4l1.5-.5z"/></>,
    file: <><path d="M14 2H5v20h14V7zM14 2v6h5M8 12h8m-8 4h6"/></>,
    cloud: <path d="M7 18a5 5 0 1 1 .5-10A6 6 0 0 1 19 10a4 4 0 0 1 0 8Z"/>,
    search: <><circle cx="10" cy="10" r="6"/><path d="m15 15 6 6"/></>,
    pulse: <path d="M2 12h5l3-8 4 16 3-8h5"/>,
    check: <path d="m5 12 4 4L19 6"/>,
    upload: <><path d="M12 16V3m-5 5 5-5 5 5M4 16v5h16v-5"/></>,
  };
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{paths[name] || paths.shield}</svg>;
}

const humanReason = {
  disabled: 'AI is disabled. Deterministic review is fully available.',
  distributed_quota_required: 'Hosted AI is locked until shared quotas are verified.',
  configuration_or_index_unavailable: 'AI documentation index or configuration is unavailable.',
  missing_api_key: 'The server has no Gemini API key configured.',
  secret_unavailable: 'The server could not read its protected Gemini key.',
  enrichment_unavailable: 'AI is unavailable or its usage limit was reached. Built-in guidance is shown.',
  no_findings: 'No matched findings require an explanation.',
};

function Statement({ entry }) {
  const url = entry.citation && documentationUrl(entry.citation.url);
  return <li>{entry.text}{url && <a href={url} target="_blank" rel="noopener noreferrer">{entry.citation.title} ↗</a>}</li>;
}

function EvidenceTrace({ advisory }) {
  const trace = advisory.evidence_trace || {};
  const retrieved = Array.isArray(trace.retrieved_material) ? trace.retrieved_material : [];
  const inference = trace.model_inference === 'selected_vetted_statement_ids_only'
    ? 'Gemini selected vetted statement IDs only; it did not write the displayed text.'
    : 'No model inference occurred.';
  return <div className="evidence-trace" aria-label="Evidence trace">
    <strong>Evidence trace</strong>
    <p>{trace.evidence_missing ? 'Evidence missing: no retrieved documents were used.' : `Retrieved material: ${retrieved.length} cited source excerpt(s).`}</p>
    <p>Model inference: {inference}</p>
    {trace.note && <p>{trace.note}</p>}
  </div>;
}

const pages = [
  { id: 'review', name: 'Risk review', icon: 'grid' },
  { id: 'status', name: 'Engine status', icon: 'pulse' },
  { id: 'architecture', name: 'How it works', icon: 'book' },
];

const stages = [
  { title: 'Terraform plan', detail: 'Planned resource changes', icon: 'file' },
  { title: 'Rule engine', detail: 'Severity and CI threshold', icon: 'shield' },
  { title: 'Review report', detail: 'Evidence and next steps', icon: 'book' },
];

function WorkflowDiagram() {
  return <div className="workflow" aria-label="Plan review workflow">
    <ol>{stages.map(stage => <li key={stage.title}>
      <span className="stage-icon"><Icon name={stage.icon} size={20}/></span>
      <span><strong>{stage.title}</strong><small>{stage.detail}</small></span>
    </li>)}</ol>
  </div>;
}

export default function App() {
  const main = useRef(null);
  const [theme, setTheme] = useState(() => localStorage.getItem('infraguard-theme') === 'light' ? 'light' : 'dark');
  const [section, setSection] = useState('review');
  const [scenarios, setScenarios] = useState([]);
  const [health, setHealth] = useState(null);
  const [healthFailed, setHealthFailed] = useState(false);
  const [healthAttempt, setHealthAttempt] = useState(0);
  const [checkingHealth, setCheckingHealth] = useState(true);
  const [sampleError, setSampleError] = useState('');
  const [loadAttempt, setLoadAttempt] = useState(0);
  const [selected, setSelected] = useState('');
  const [mode, setMode] = useState('scenarios');
  const [plan, setPlan] = useState('');
  const [readingPlan, setReadingPlan] = useState(false);
  const [threshold, setThreshold] = useState('high');
  const [result, setResult] = useState(null);
  const [source, setSource] = useState(null);
  const [advisory, setAdvisory] = useState(null);
  const [loading, setLoading] = useState(false);
  const [aiLoading, setAiLoading] = useState(false);
  const [error, setError] = useState('');
  const [aiError, setAiError] = useState('');
  const [filter, setFilter] = useState('all');
  const [search, setSearch] = useState('');

  function resetReview() { setResult(null); setSource(null); setAdvisory(null); setAiError(''); }

  function navigate(next) {
    setSection(next);
    main.current?.scrollIntoView({ block: 'start' });
  }

  function changeMode(next) {
    if (mode === next) return;
    setMode(next);
    setError('');
    resetReview();
  }

  function retrySamples() {
    setSampleError('');
    setLoadAttempt(attempt => attempt + 1);
  }

  function checkHealth() {
    setCheckingHealth(true);
    setHealthFailed(false);
    setHealthAttempt(attempt => attempt + 1);
  }

  useEffect(() => { document.documentElement.dataset.theme = theme; localStorage.setItem('infraguard-theme', theme); }, [theme]);
  useEffect(() => {
    let active = true;
    request('/scenarios').then(data => {
      if (!active) return;
      setScenarios(data.scenarios);
      setSelected(data.scenarios.find(item => item.id === 'public-ssh')?.id
        || data.scenarios.find(item => item.id === 'create-before-destroy')?.id
        || data.scenarios[0]?.id || '');
      if (!data.scenarios.length) setSampleError('No sample plans are available.');
    }).catch(e => { if (active) setSampleError(e.message); });
    return () => { active = false; };
  }, [loadAttempt]);
  useEffect(() => {
    let active = true;
    request('/health').then(status => { if (active) setHealth(status); })
      .catch(() => { if (active) { setHealth(null); setHealthFailed(true); } })
      .finally(() => { if (active) setCheckingHealth(false); });
    return () => { active = false; };
  }, [healthAttempt]);

  async function analyze() {
    const useSample = mode === 'scenarios';
    setLoading(true); setError(''); setResult(null); setAdvisory(null); setAiError('');
    try {
      const rawPlan = useSample ? JSON.stringify((await request(`/scenarios/${selected}`)).plan) : plan;
      JSON.parse(rawPlan); // Syntax check only; preserve duplicate keys for the server to reject.
      const body = '{"plan":' + rawPlan + ',"threshold":' + JSON.stringify(threshold) + '}';
      if (new TextEncoder().encode(body).length > 1048576) throw new Error('This plan exceeds the 1 MiB upload limit.');
      const data = await request('/analyze', { method: 'POST', body });
      setResult(data); setSource(useSample ? selected : null); setFilter('all'); setSearch('');
    } catch (e) { setError(e instanceof SyntaxError ? 'Enter valid Terraform plan JSON before analyzing.' : e.message); }
    finally { setLoading(false); }
  }

  async function explain() {
    setAiLoading(true); setAiError('');
    try {
      const data = await request('/explanations', { method: 'POST', body: JSON.stringify({ scenario_id: source }) });
      setAdvisory(data.advisory); setHealth(current => ({ ...current, ai: data.ai }));
    } catch (e) { setAiError(e.message); }
    finally { setAiLoading(false); }
  }

  async function upload(event) {
    const file = event.target.files[0];
    if (!file) return;
    event.target.value = '';
    setPlan('');
    resetReview();
    setError('');
    if (file.size > 1048576) {
      setError('This plan exceeds the 1 MiB upload limit.');
      return;
    }
    setReadingPlan(true);
    try { setPlan(await file.text()); }
    catch { setError('The file could not be read.'); }
    finally { setReadingPlan(false); }
  }

  function sourceKeys(event) {
    const keys = ['ArrowLeft', 'ArrowRight', 'Home', 'End'];
    if (!keys.includes(event.key)) return;
    const tabs = [...event.currentTarget.querySelectorAll('[role=tab]')];
    const index = tabs.indexOf(event.target);
    if (index < 0) return;
    event.preventDefault();
    const next = event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1
      : (index + (event.key === 'ArrowRight' ? 1 : -1) + tabs.length) % tabs.length;
    if (!tabs[next].disabled) { tabs[next].click(); tabs[next].focus(); }
  }

  const selectedScenario = scenarios.find(item => item.id === selected);
  const report = result?.report;
  const findings = report?.findings || [];
  const ai = health?.ai;
  const busy = loading || aiLoading || readingPlan;
  const isSample = mode === 'scenarios';
  const engineOnline = !checkingHealth && !healthFailed && health?.status === 'ok';
  const engineStatus = checkingHealth ? 'Checking review API…' : engineOnline ? 'Review engine online' : 'Engine status unavailable';
  const resources = (report?.resources || []).filter(resource => {
    const matches = findings.filter(item => item.address === resource.address);
    return resource.address.toLowerCase().includes(search.toLowerCase()) && (filter === 'all' || matches.some(item => item.severity === filter));
  });

  return <div className="shell">
    <a className="skip-link" href="#review-main">Skip to review</a>
    <aside className="sidebar">
      <a className="brand" aria-label="InfraGuard AI home" href="#review-main" onClick={() => navigate('review')}>
        <span className="brand-symbol"><Icon name="shield" size={23}/></span><span>InfraGuard<span className="ai-word"> AI</span><small>Infrastructure review</small></span>
      </a>
      <div className="navigation">
        <span className="nav-label">Workspace</span>
        <nav aria-label="Main navigation">{pages.map(page =>
          <button key={page.id} aria-current={section === page.id ? 'page' : undefined} onClick={() => navigate(page.id)}><Icon name={page.icon} size={18}/>{page.name}</button>
        )}</nav>
      </div>
      <div className="sidebar-footer">
        <a href="https://github.com/taditharun/infra-pr-risk-review">GitHub repository <Icon name="arrow" size={14}/></a>
      </div>
    </aside>
    <div className="main-shell">
      <header className="topbar">
        <div className="breadcrumb">Workspace <span aria-hidden="true">/</span> <strong>{pages.find(page => page.id === section).name}</strong></div>
        <div className="top-actions">
          <span className={'engine-status' + (engineOnline ? ' online' : '')}><span className="dot"/>{engineStatus}</span>
          <button className="icon-button" aria-label={`Switch to ${theme === 'dark' ? 'light' : 'dark'} mode`} onClick={() => setTheme(theme === 'dark' ? 'light' : 'dark')}><Icon name={theme === 'dark' ? 'sun' : 'moon'}/></button>
        </div>
      </header>
      <main id="review-main" ref={main} tabIndex={-1}>
        {section === 'review' && <header className="review-hero">
          <div className="hero-copy">
            <span className="eyebrow">Terraform change review</span>
            <h1>See the risk <em>before you deploy.</em></h1>
            <p>See what Terraform will change, why it matters, and what to check before approving the plan.</p>
          </div>
          <WorkflowDiagram/>
        </header>}

        {section === 'review' && <>
          <div className="workspace-grid">
          <section className="panel analysis-panel" aria-labelledby="analyze-heading">
            <div className="panel-heading">
              <div className="heading-with-icon">
                <span className="tinted-icon"><Icon name="file" size={21}/></span>
                <div><h2 id="analyze-heading" tabIndex={-1}>Review workspace</h2><p>Choose a built-in scenario or upload a sanitized plan.</p></div>
              </div>
              <span className="label-neutral">Read-only analysis</span>
            </div>
            <div className="tabs" role="tablist" aria-label="Plan source" onKeyDown={sourceKeys}>
              <button role="tab" id="sample-tab" aria-controls="sample-panel" tabIndex={isSample ? 0 : -1} aria-selected={isSample} onClick={() => changeMode('scenarios')} disabled={busy}><Icon name="grid" size={16}/>Sample scenarios</button>
              <button role="tab" id="upload-tab" aria-controls="upload-panel" tabIndex={isSample ? -1 : 0} aria-selected={!isSample} onClick={() => changeMode('upload')} disabled={busy}><Icon name="upload" size={16}/>Upload a plan</button>
            </div>
            {isSample ? <div className="sample-picker" id="sample-panel" role="tabpanel" aria-labelledby="sample-tab">
              {scenarios.length > 0 && <fieldset disabled={busy} className="sample-grid">
                <legend className="sr-only">Sample scenario</legend>
                {scenarios.map(item => <label key={item.id} className="sample-card">
                  <input type="radio" className="sr-only" name="scenario" value={item.id} aria-labelledby={`${item.id}-title`} aria-describedby={`${item.id}-description`} checked={selected === item.id} onChange={() => { setSelected(item.id); setError(''); resetReview(); }}/>
                  <span className="sample-card-face">
                    <span className="sample-check" aria-hidden="true"><Icon name="check" size={12}/></span>
                    <strong id={`${item.id}-title`}>{item.name}</strong>
                    <small id={`${item.id}-description`}>{item.description}</small>
                  </span>
                </label>)}
              </fieldset>}
              {!scenarios.length && !sampleError && <p role="status">Loading sample scenarios…</p>}
              {sampleError && <div className="sample-error"><p role="alert">Couldn’t load the sample list. {sampleError}</p><button className="secondary" onClick={retrySamples}>Retry loading samples</button></div>}
            </div> : <div className="upload-area" id="upload-panel" role="tabpanel" aria-labelledby="upload-tab">
              <div><label className="file-input">Choose JSON file<input type="file" accept=".json,application/json" onChange={upload} disabled={busy}/></label><span>1 MiB maximum · 500 resources · JSON only</span></div>
              {readingPlan && <p role="status">Reading the plan file…</p>}
              <label htmlFor="plan-json">Terraform plan JSON</label>
              <textarea id="plan-json" value={plan} onChange={e => { setPlan(e.target.value); setError(''); resetReview(); }} disabled={busy} placeholder={'{ "format_version": "1.0", "resource_changes": [...] }'} spellCheck="false"/>
              <p>Remove secrets before submitting. The API processes plans without storing them.</p>
            </div>}
            <div className="analysis-footer">
              <label className="threshold">Fail on<select value={threshold} onChange={e => { setThreshold(e.target.value); setError(''); resetReview(); }} disabled={busy}>{['none', 'low', 'medium', 'high', 'critical'].map(value => <option key={value}>{value}</option>)}</select></label>
              <button className="primary run-sample" onClick={analyze} disabled={busy || (isSample ? !selectedScenario : !plan.trim())}>
                {loading ? <><span className="spinner"/>Running review…</> : <>{isSample ? 'Run sample review' : 'Analyze plan'}<Icon name="arrow" size={18}/></>}
              </button>
            </div>
            {error && <div className="error-banner" role="alert">{error}</div>}
          </section>
          <div className="report-column">
            <div aria-live="polite" className="sr-only">{report ? 'Analysis complete.' : ''}</div>
            <ReviewResults result={result} loading={loading} sourceName={source ? scenarios.find(item => item.id === source)?.name || 'Synthetic scenario' : 'Uploaded plan'}>
              <div className="resource-tools"><div className="filter-tabs">{['all', 'high', 'medium'].map(value => <button key={value} className={filter === value ? 'active' : ''} onClick={() => setFilter(value)}>{value === 'all' ? 'All resources' : value === 'high' ? 'High' : 'Medium'}</button>)}</div><label className="search-input"><Icon name="search" size={14}/><input aria-label="Search resources" value={search} onChange={e => setSearch(e.target.value)} placeholder="Find resource…"/></label></div>
              {!resources.length ? <div className="empty-state"><h3>No matching resources</h3><p>Adjust the filter or search query.</p></div> : <div className="resource-list">{resources.map(resource => {
                const matches = findings.filter(item => item.address === resource.address);
                const severity = matches.some(item => item.severity === 'critical') ? 'critical' : matches.some(item => item.severity === 'high') ? 'high' : matches.some(item => item.severity === 'medium') ? 'medium' : matches.length ? 'low' : null;
                return <details className="resource-item" key={resource.address} open={resources.length === 1}><summary><span className="resource-icon"><Icon name={resource.resource_type?.includes('iam') ? 'shield' : 'cloud'}/></span><div><strong>{resource.address}</strong><div className="resource-meta"><code>{resource.actions.join(' → ')}</code>{resource.actions.includes('delete') && <span className="review-required">[Review required]</span>}</div></div><span className={'severity ' + (severity || 'unmatched')}>{severity || 'No matched rules'}</span><span className="expand">⌄</span></summary><div className="finding-list">{matches.length ? matches.map(item => <article className="finding" key={item.rule_id}><div><span className={'severity ' + item.severity}>{item.severity}</span><code>{item.rule_id}</code></div><p>{item.explanation}</p><div className="remediation"><strong>REVIEWER ACTION</strong><p>{item.reviewer_action}</p></div></article>) : <p>No configured rules matched this resource. Review the full deployment context before approval.</p>}</div></details>;
              })}</div>}
            </ReviewResults>
            {report && <aside className="panel ai-panel">
              <div className="panel-heading">
                <div className="heading-with-icon"><Icon name="spark"/><h2>Reviewer guidance</h2></div>
                {source && <span className={'ai-status ' + (ai?.available ? 'ready' : '')}>{ai?.available ? 'AI available' : 'Built-in'}</span>}
              </div>
              <div className="ai-content">
                <p className="availability-note">{!source ? 'For uploaded plans, expand a finding to see the suggested next step.' : ai?.available ? 'Get optional guidance based on AWS and Terraform documentation.' : 'Get built-in guidance for this sample.'}</p>
                {source && <button className="secondary full-width" disabled={busy} onClick={explain}>
                  {aiLoading ? <><span className="spinner"/>Retrieving guidance…</> : <><Icon name="spark" size={16}/>{ai?.available ? 'Explain this scenario' : 'Show built-in guidance'}</>}
                </button>}
                {aiError && <p role="alert" className="error-text">{aiError}</p>}
                {advisory && <div className="advisory">
                  <span className="label-neutral">
                    {advisory.status === 'saved' ? 'Saved sample · offline only'
                      : advisory.status === 'fallback' ? 'Built-in fallback · evidence missing'
                        : advisory.status === 'cached' ? 'Validated retrieved evidence · cached' : 'Validated retrieved evidence'}
                  </span>
                  {advisory.status === 'fallback' && <p>{humanReason[advisory.reason] || 'Validated AI evidence is unavailable. Built-in guidance is shown.'}</p>}
                  <EvidenceTrace advisory={advisory}/>
                  {advisory.items.map(item => <article key={item.rule_id}>
                    <h4>{item.rule_id}</h4>
                    {[['explanations', 'Why review'], ['impacts', 'Potential impact'], ['remediations', 'Recommendation']].map(([key, label]) =>
                      <div key={key}><strong>{label}</strong><ul>{item[key].map((entry, index) => <Statement key={index} entry={entry}/>)}</ul></div>)}
                  </article>)}
                </div>}
              </div>
            </aside>}
          </div>
          </div>
        </>}
        {section === 'status' && <section aria-labelledby="status-title">
          <header className="page-heading">
            <div><span className="eyebrow">Service health</span><h1 id="status-title">Engine status</h1><p>Check the live API that powers Terraform reviews.</p></div>
            <button className="secondary" disabled={checkingHealth} onClick={checkHealth}><Icon name="pulse" size={18}/>{checkingHealth ? 'Checking…' : 'Refresh status'}</button>
          </header>
          <dl className="status-grid" aria-live="polite">
            <div className="panel"><dt>Review API</dt><dd><span>{checkingHealth ? 'Checking…' : healthFailed ? 'Unavailable' : engineOnline ? 'Operational' : 'Status unknown'}</span><small>Live response from <code>/api/health</code></small></dd></div>
            <div className="panel"><dt>Analysis engine</dt><dd>{health?.engine === 'deterministic' ? 'Deterministic rules' : 'Status unknown'}<small>Evaluates planned resource actions</small></dd></div>
            <div className="panel"><dt>Reviewer guidance</dt><dd>{!health ? 'Status unknown' : ai?.available ? 'AI available' : 'Built-in guidance'}<small>Explanations for built-in scenarios</small></dd></div>
          </dl>
          <p className="status-note">CloudWatch metrics and historical uptime are outside this live status check.</p>
        </section>}
        {section === 'architecture' && <section aria-labelledby="architecture-title">
          <header className="page-heading"><div><span className="eyebrow">Architecture</span><h1 id="architecture-title">How InfraGuard reviews a plan</h1><p>Follow a proposed change from Terraform to reviewer evidence.</p></div></header>
          <div className="panel architecture-panel">
            <WorkflowDiagram/>
            <div className="architecture-copy"><h2>From AWS delivery to rule evaluation</h2><p>CloudFront serves the React app from private S3. Its API routes reach a FastAPI service on AWS Lambda through API Gateway.</p><p>The Python engine evaluates the plan and returns a deterministic report. React displays its findings and exports the same evidence as JSON or Markdown.</p><p>For built-in scenarios, reviewer guidance can cite curated AWS and Terraform documentation. The rule engine owns the severity and CI decision.</p></div>
          </div>
        </section>}
        <footer className="main-footer"><span><Icon name="shield" size={14}/>Infrastructure review assistant. Human approval required.</span><span>Python · Terraform · FastAPI · React</span></footer>
      </main>
    </div>
  </div>;
}
