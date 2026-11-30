import React, { useEffect, useState } from 'react';
import { documentationUrl, request } from './api.js';
import ReviewResults from './ReviewResults.jsx';

function Icon({ name, size = 20 }) {
  const paths = {
    shield: <><path d="m12 3 8 3v6c0 4-5 7-8 9-3-2-8-5-8-9V6z"/><path d="m8 12 3 3 5-6"/></>,
    grid: <><rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/></>,
    pulse: <path d="M2 12h5l3-8 4 16 3-8h5"/>,
    book: <><path d="M12 5v16M3 4c4-1 6 0 9 1 3-1 5-2 9-1v15c-4-1-6 0-9 1-3-1-5-2-9-1z"/></>,
    arrow: <path d="M5 12h14m-6-6 6 6-6 6"/>,
    download: <><path d="M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5"/></>,
    sun: <><circle cx="12" cy="12" r="4"/><path d="M12 1v2m0 18v2M1 12h2m18 0h2M4 4l2 2m12 12 2 2M4 20l2-2M18 6l2-2"/></>,
    moon: <path d="M20 14A9 9 0 0 1 10 4a9 9 0 1 0 10 10Z"/>,
    spark: <><path d="m12 3 2.5 6.5L21 12l-6.5 2.5L12 21l-2.5-6.5L3 12l6.5-2.5z"/><path d="m20 2 .5 1.5L22 4l-1.5.5L20 6l-.5-1.5L18 4l1.5-.5z"/></>,
    file: <><path d="M14 2H5v20h14V7zM14 2v6h5M8 12h8m-8 4h6"/></>,
    cloud: <path d="M7 18a5 5 0 1 1 .5-10A6 6 0 0 1 19 10a4 4 0 0 1 0 8Z"/>,
    search: <><circle cx="10" cy="10" r="6"/><path d="m15 15 6 6"/></>,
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

export default function App() {
  const [theme, setTheme] = useState(() => localStorage.getItem('infraguard-theme') || (matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark'));
  const [section, setSection] = useState('review');
  const [scenarios, setScenarios] = useState([]);
  const [health, setHealth] = useState(null);
  const [selected, setSelected] = useState('create-before-destroy');
  const [mode, setMode] = useState('scenarios');
  const [plan, setPlan] = useState('');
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

  useEffect(() => { document.documentElement.dataset.theme = theme; localStorage.setItem('infraguard-theme', theme); }, [theme]);
  useEffect(() => {
    let active = true;
    Promise.all([request('/scenarios'), request('/health')]).then(([data, status]) => {
      if (active) {
        setScenarios(data.scenarios); setHealth(status);
        setSelected(current => data.scenarios.some(item => item.id === 'public-ssh') ? 'public-ssh'
          : data.scenarios.some(item => item.id === current) ? current : data.scenarios[0]?.id || '');
      }
    }).catch(e => { if (active) setError(e.message); });
    return () => { active = false; };
  }, []);

  async function analyze(sampleId) {
    const useSample = typeof sampleId === 'string' || mode === 'scenarios';
    const scenarioId = typeof sampleId === 'string' ? sampleId : selected;
    if (useSample) setMode('scenarios');
    setLoading(true); setError(''); setResult(null); setAdvisory(null); setAiError('');
    try {
      const rawPlan = useSample ? JSON.stringify((await request(`/scenarios/${scenarioId}`)).plan) : plan;
      JSON.parse(rawPlan); // Syntax check only; preserve duplicate keys for the server to reject.
      const body = '{"plan":' + rawPlan + ',"threshold":' + JSON.stringify(threshold) + '}';
      if (new TextEncoder().encode(body).length > 1048576) throw new Error('This plan exceeds the 1 MiB upload limit.');
      const data = await request('/analyze', { method: 'POST', body });
      setResult(data); setSource(useSample ? scenarioId : null); setFilter('all'); setSearch('');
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
    if (file.size > 1048576) { setError('This plan exceeds the 1 MiB upload limit.'); return; }
    try { setPlan(await file.text()); resetReview(); setError(''); } catch { setError('The file could not be read.'); }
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
  const resources = (report?.resources || []).filter(resource => {
    const matches = findings.filter(item => item.address === resource.address);
    return resource.address.toLowerCase().includes(search.toLowerCase()) && (filter === 'all' || matches.some(item => item.severity === filter));
  });

  return <div className="shell">
    <a className="skip-link" href="#review-main">Skip to review</a>
    <aside className="sidebar">
      <a className="brand" aria-label="InfraGuard AI home" href="#review" onClick={() => setSection('review')}><span className="brand-symbol"><Icon name="shield" size={25}/></span><span>InfraGuard<span className="ai-word">AI</span><small>INFRASTRUCTURE INTELLIGENCE</small></span></a>
      <div className="workspace"><span className="workspace-icon">IG</span><div>Portfolio workspace<small>Interactive demonstration</small></div><span className="workspace-chevron">⌄</span></div>
      <div className="nav-label">WORKSPACE</div>
      <nav aria-label="Main navigation">
        <button className={section === 'review' ? 'nav-active' : ''} onClick={() => setSection('review')}><Icon name="grid"/>Risk review<span className="nav-badge">PLAN</span></button>
        <button className={section === 'observability' ? 'nav-active' : ''} onClick={() => setSection('observability')}><Icon name="pulse"/>Observability<span className="soon">SOON</span></button>
        <button className={section === 'architecture' ? 'nav-active' : ''} onClick={() => setSection('architecture')}><Icon name="book"/>How it works</button>
      </nav>
      <div className="sidebar-note"><Icon name="shield"/><strong>Built for human review</strong><p>Explainable rules. Evidence-backed guidance. You make the deployment decision.</p><span className="small-pill">No infrastructure deployed</span></div>
      <div className="sidebar-footer"><span className={'dot ' + (health ? 'green' : 'muted-dot')}/>{health ? 'Deterministic engine online' : 'Connecting to API'}<small>InfraGuard AI · Local preview</small></div>
    </aside>
    <div className="main-shell">
      <header className="topbar"><div className="breadcrumb">Workspace <span>/</span> <strong>{section === 'review' ? 'Risk review' : section === 'observability' ? 'Observability' : 'How it works'}</strong></div><div className="top-actions"><span className="demo-pill"><span className="dot"/>{mode === 'scenarios' ? 'SYNTHETIC DEMO' : 'PLAN REVIEW'}</span><button className="icon-button" aria-label={`Switch to ${theme === 'dark' ? 'light' : 'dark'} mode`} onClick={() => setTheme(theme === 'dark' ? 'light' : 'dark')}><Icon name={theme === 'dark' ? 'sun' : 'moon'}/></button><span className="avatar">IG</span></div></header>
      <main id="review-main" tabIndex={-1}>
        <div className="page-heading">
          <div><div className="eyebrow">PRE-DEPLOYMENT INTELLIGENCE</div>
            <h1>{section === 'review' ? 'Understand your next change.' : section === 'observability' ? 'A clearer view of your infrastructure.' : 'Deterministic at the core.'}</h1>
            <p>{section === 'review' ? 'Run a synthetic review. Understand the findings. Take the report.' : section === 'observability' ? 'The next chapter: connect operational signals to infrastructure decisions.' : 'Follow the evidence from Terraform plan to human approval.'}</p>
          </div>
          {section === 'review' ? <div className="hero-action">
            <button className="primary run-sample" onClick={() => analyze(selected)} disabled={loading || aiLoading || !selectedScenario}>
              {loading ? <><span className="spinner"/>Running review…</> : <>Run sample review<Icon name="arrow" size={18}/></>}
            </button><span>No account or cloud deployment required</span>
          </div> : <span className="version-pill">v0.7 <span>LOCAL</span></span>}
        </div>

        {section === 'review' && <>
          <section className="panel analysis-panel" aria-labelledby="analyze-heading"><div className="panel-heading"><div className="heading-with-icon"><span className="tinted-icon"><Icon name="file"/></span><div><h2 id="analyze-heading">Start with a sample change</h2><p>Ready to run. Choose another sample or upload your own plan.</p></div></div><span className="label-neutral">Read-only analysis</span></div>
            <div className="tabs" role="tablist" aria-label="Plan source" onKeyDown={sourceKeys}><button role="tab" id="sample-tab" aria-controls="sample-panel" tabIndex={mode === 'scenarios' ? 0 : -1} aria-selected={mode === 'scenarios'} onClick={() => { setMode('scenarios'); resetReview(); }} disabled={loading || aiLoading}>Sample scenarios<span>{scenarios.length || '—'}</span></button><button role="tab" id="upload-tab" aria-controls="upload-panel" tabIndex={mode === 'upload' ? 0 : -1} aria-selected={mode === 'upload'} onClick={() => { setMode('upload'); resetReview(); }} disabled={loading || aiLoading}>Upload a plan</button></div>
            {mode === 'scenarios' ? <div id="sample-panel" role="tabpanel" aria-labelledby="sample-tab">
              <div className="sample-preview"><span className="label-neutral">{selectedScenario?.category || 'Loading'}</span><h3>{selectedScenario?.name || 'Loading samples…'}</h3><p>{selectedScenario?.description}</p><span className="sample-safety">Synthetic plan · deterministic review · no infrastructure changes</span></div>
              <details className="scenario-picker"><summary>Choose another sample <span aria-hidden="true">⌄</span></summary><div className="scenario-grid">{scenarios.map((item, index) => <button key={item.id} className={'scenario ' + (selected === item.id ? 'selected' : '')} onClick={() => { setSelected(item.id); resetReview(); }} disabled={loading || aiLoading} aria-pressed={selected === item.id}><div><span className="scenario-number">0{index + 1}</span><span className="radio-dot"/></div><small>{item.category}</small><strong>{item.name}</strong><p>{item.description}</p></button>)}{!scenarios.length && <p className="empty-copy">{error ? 'Scenarios could not be loaded.' : 'Loading synthetic scenarios…'}</p>}</div></details></div> : <div className="upload-area" id="upload-panel" role="tabpanel" aria-labelledby="upload-tab"><div><label className="file-input">Choose JSON file<input type="file" accept=".json,application/json" onChange={upload} disabled={loading || aiLoading}/></label><span>1 MiB maximum · 500 resources · JSON only</span></div><label htmlFor="plan-json">Terraform plan JSON</label><textarea id="plan-json" value={plan} onChange={e => { setPlan(e.target.value); resetReview(); }} disabled={loading || aiLoading} placeholder={'{ "format_version": "1.0", "resource_changes": [...] }'} spellCheck="false"/><p>Plans stay in browser memory and are processed transiently by the API. Remove secrets before uploading. AI is restricted to sample scenarios.</p></div>}
            <div className="analysis-footer"><span><Icon name="shield" size={15}/>Deterministic rules always run first</span><div><label className="threshold">Fail on<select value={threshold} onChange={e => { setThreshold(e.target.value); resetReview(); }} disabled={loading || aiLoading}>{['none', 'low', 'medium', 'high', 'critical'].map(value => <option key={value}>{value}</option>)}</select></label>{mode === 'upload' && <button className="secondary" onClick={() => analyze()} disabled={loading || aiLoading || (mode === 'scenarios' ? !scenarios.length : !plan.trim())}>{loading ? <><span className="spinner"/>Analyzing…</> : <>Analyze plan<Icon name="arrow" size={17}/></>}</button>}</div></div>
          </section>
          {error && <div className="error-banner" role="alert">{error}</div>}
          <div aria-live="polite" className="sr-only">{loading ? 'Analysis in progress' : report ? `Analysis complete. ${report.summary.finding_count} findings.` : ''}</div>
          <div className="results-grid">
            <ReviewResults result={result} sourceName={source ? scenarios.find(item => item.id === source)?.name || 'Synthetic scenario' : 'Uploaded plan'}>
              <div className="resource-tools"><div className="filter-tabs">{['all', 'high', 'medium'].map(value => <button key={value} className={filter === value ? 'active' : ''} onClick={() => setFilter(value)}>{value === 'all' ? 'All resources' : value === 'high' ? 'High' : 'Medium'}</button>)}</div><label className="search-input"><Icon name="search" size={14}/><input aria-label="Search resources" value={search} onChange={e => setSearch(e.target.value)} placeholder="Find resource…"/></label></div>
              {!report ? <div className="empty-state"><span className="empty-icon"><Icon name="file" size={29}/></span><h3>Your next change, understood.</h3><p>Run an analysis to see resource changes,<br/>risk findings, and reviewer recommendations.</p><span>Start with a synthetic scenario above ↑</span></div> : !resources.length ? <div className="empty-state"><h3>No matching resources</h3><p>Adjust the filter or search query.</p></div> : <div className="resource-list">{resources.map(resource => {
                const matches = findings.filter(item => item.address === resource.address);
                const severity = matches.some(item => item.severity === 'critical') ? 'critical' : matches.some(item => item.severity === 'high') ? 'high' : matches.some(item => item.severity === 'medium') ? 'medium' : matches.length ? 'low' : null;
                return <details className="resource-item" key={resource.address} open={resources.length === 1}><summary><span className="resource-icon"><Icon name={resource.resource_type?.includes('iam') ? 'shield' : 'cloud'}/></span><div><strong>{resource.address}</strong><div className="resource-meta"><code>{resource.actions.join(' → ')}</code>{resource.actions.includes('delete') && <span className="review-required">[Review required]</span>}</div></div><span className={'severity ' + (severity || 'unmatched')}>{severity || 'No matched rules'}</span><span className="expand">⌄</span></summary><div className="finding-list">{matches.length ? matches.map(item => <article className="finding" key={item.rule_id}><div><span className={'severity ' + item.severity}>{item.severity}</span><code>{item.rule_id}</code></div><p>{item.explanation}</p><div className="remediation"><strong>REVIEWER ACTION</strong><p>{item.reviewer_action}</p></div></article>) : <p>No configured rules matched this resource. Review the full deployment context before approval.</p>}</div></details>;
              })}</div>}
            </ReviewResults>
            <aside className="panel ai-panel">
              <div className="panel-heading">
                <div className="heading-with-icon"><Icon name="spark"/><h2>AI risk intelligence</h2></div>
                <span className={'ai-status ' + (ai?.available ? 'ready' : '')}>
                  <span className="dot"/>{!ai ? 'Checking' : ai.available ? 'Configured' : 'Unavailable'}
                </span>
              </div>
              <div className="ai-content">
                <span className="eyebrow">CONTEXT, WITH EVIDENCE</span>
                <h3>Understand the why.</h3>
                <p>Optional Gemini guidance grounded in curated AWS and Terraform documentation.</p>
                <div className="ai-boundary"><Icon name="shield" size={17}/><span>AI cannot change severity or policy decisions.</span></div>
                <p className="availability-note">{ai?.available ? 'Configured for synthetic scenarios. Provider availability is checked when you request guidance.' : humanReason[ai?.reason] || 'AI is not ready. Built-in reviewer guidance remains available.'}</p>
                <button className="secondary full-width" disabled={!source || !report || aiLoading || loading} onClick={explain}>
                  {aiLoading ? <><span className="spinner"/>Retrieving guidance…</> : <><Icon name="spark" size={16}/>{ai?.available ? 'Explain this scenario' : 'Show built-in guidance'}</>}
                </button>
                {report && !source && <p className="availability-note">AI explanations for uploaded plans are disabled. Use an approved synthetic scenario.</p>}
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
                <div className="source-note"><Icon name="book" size={15}/><span>Official documentation sources only.<br/>Citations appear with validated AI guidance.</span></div>
              </div>
            </aside>
          </div>
          <section className="observability-teaser"><span className="tinted-icon"><Icon name="pulse"/></span><div><h3>From change intelligence to operational awareness.</h3><p>CloudWatch metrics and incident summaries are planned. No live telemetry is connected.</p></div><button className="text-button" onClick={() => setSection('observability')}>Explore observability<Icon name="arrow" size={16}/></button></section>
        </>}
        {section === 'observability' && <section className="panel future-panel"><span className="empty-icon"><Icon name="pulse" size={40}/></span><span className="label-neutral">NOT CONNECTED</span><h2>Operational signals belong here.</h2><p>CloudWatch metrics, Lambda health, alarm history, and AI-assisted incident summaries will appear after an approved AWS integration.</p><div className="future-grid">{['CloudWatch metrics', 'Lambda health', 'Incident history', 'Usage & cost alarms'].map(label => <div key={label}><Icon name="pulse"/><strong>{label}</strong><span>Awaiting integration</span></div>)}</div><p>No cloud resources have been provisioned. There are no live metrics to display.</p></section>}
        {section === 'architecture' && <section className="panel architecture-panel"><h2>One source of truth. Optional intelligence.</h2><div className="flow">{['Terraform plan JSON', 'Deterministic risk rules', 'Severity & CI threshold', 'Human review'].map((label, index) => <div key={label}><span>0{index + 1}</span><strong>{label}</strong></div>)}</div><p>The API wraps the existing Python risk engine. It returns a versioned report without persisting the submitted plan. React presents the findings and downloads that same deterministic evidence.</p><p>For approved synthetic scenarios, Gemini can select vetted statements from retrieved official documentation. It receives built-in rule IDs and curated context. Sensitive plan values, browser keys, and arbitrary recommendations do not enter that path.</p><div className="ai-boundary"><Icon name="shield"/><span>Hosted AI stays locked until DynamoDB atomic quota enforcement has been verified. An unavailable AI service always falls back to built-in guidance.</span></div></section>}
        <footer className="main-footer"><span><Icon name="shield" size={14}/>Infrastructure review assistant. Human approval required.</span><span>Python · Terraform · FastAPI · React</span></footer>
      </main>
    </div>
  </div>;
}
