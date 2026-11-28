import React, { useEffect, useRef, useState } from 'react';
import { download } from './api.js';

const severityOrder = { critical: 4, high: 3, medium: 2, low: 1 };

export function orderedFindings(findings) {
  // Sort a copy for display. The canonical report and its download order stay intact.
  return [...findings].sort((a, b) => (severityOrder[b.severity] || 0) - (severityOrder[a.severity] || 0));
}

export function SeverityBadge({ severity, children }) {
  return <span className={`severity ${severity}`}>{severity}{children}</span>;
}

function Finding({ finding }) {
  return (
    <details className="review-finding">
      <summary>
        <SeverityBadge severity={finding.severity} />
        <span className="finding-title">
          <strong>{finding.explanation}</strong>
          <code>{finding.address}</code>
          <span className="finding-action-preview"><code>{finding.actions.join(' → ')}</code>
            {finding.actions.includes('delete') && <span className="review-required">[Review required]</span>}
          </span>
        </span>
        <span className="finding-disclosure" aria-hidden="true">⌄</span>
      </summary>
      <div className="finding-detail">
        <h4>Evidence in this report</h4>
        <dl>
          <div><dt>Rule ID</dt><dd><code>{finding.rule_id}</code></dd></div>
          <div><dt>Resource type</dt><dd><code>{finding.resource_type || 'Not provided'}</code></dd></div>
          <div><dt>Planned actions</dt><dd><code>{finding.actions.join(' → ')}</code></dd></div>
          <div><dt>Severity</dt><dd>{finding.severity}</dd></div>
        </dl>
        <p className="evidence-note">These are the rule and action facts returned by the deterministic engine. Raw Terraform attribute values are excluded from the report.</p>
        <div className="remediation"><strong>Suggested next step</strong><p>{finding.reviewer_action}</p></div>
      </div>
    </details>
  );
}

export default function ReviewResults({ result, sourceName, children }) {
  const [view, setView] = useState('findings');
  const heading = useRef(null);
  const report = result?.report;

  useEffect(() => {
    setView('findings');
    if (report) {
      heading.current?.focus({ preventScroll: true });
      heading.current?.scrollIntoView({ block: 'start' });
    }
  }, [report]);

  if (!report) {
    return <section className="panel review-empty" aria-labelledby="review-empty-heading">
      <span className="eyebrow">YOUR FIRST REVIEW</span>
      <h2 id="review-empty-heading">One sample. Clear next steps.</h2>
      <p>Explore a real response from the risk engine using synthetic infrastructure. Nothing is deployed.</p>
      <ol className="review-steps">
        <li><strong>Run the sample</strong><span>See exactly which infrastructure actions are planned.</span></li>
        <li><strong>Open a finding</strong><span>See its rule, planned actions, and suggested next step.</span></li>
        <li><strong>Take the report</strong><span>Download the same evidence as JSON or Markdown.</span></li>
      </ol>
    </section>;
  }

  const actions = report.summary.actions;
  const changes = [
    ['Create', actions.creation || 0], ['Update', actions.modification || 0],
    ['Delete', actions.deletion || 0], ['Replace', actions.replacement || 0],
    ['No-op', actions['no-op'] || 0],
  ];
  if (actions.read) changes.push(['Read', actions.read]);
  if (actions.other) changes.push(['Other', actions.other]);

  return <section className="review-results" aria-labelledby="review-results-heading">
    <div className="review-summary-top">
      <div>
        <span className="eyebrow">REVIEW COMPLETE · {report.decision.source}</span>
        <h2 id="review-results-heading" ref={heading} tabIndex={-1}>Your review results</h2>
        <p>{sourceName} <span aria-hidden="true">·</span> {report.summary.resource_count} {report.summary.resource_count === 1 ? 'resource' : 'resources'} reviewed <span aria-hidden="true">·</span> {report.summary.finding_count} {report.summary.finding_count === 1 ? 'finding' : 'findings'}</p>
      </div>
      <div className="report-downloads" role="group" aria-label="Download risk report">
        <span>Take the report</span>
        <div className="download-actions">
          <button aria-label="Download JSON report" onClick={() => download(JSON.stringify(report, null, 2), 'json')}>↓ JSON</button>
          <button aria-label="Download Markdown report" onClick={() => download(result.markdown, 'markdown')}>↓ Markdown</button>
        </div>
      </div>
    </div>

    <dl className="change-counts" aria-label="Planned change counts">
      {changes.map(([label, count]) => <div key={label}><dt>{label}</dt><dd>{count}</dd></div>)}
    </dl>
    <p className="change-count-note">Replacements include deletion and are counted once as “Replace”.</p>

    <div className={'decision-banner ' + (report.decision.failed ? 'decision-failed' : '')}>
      <span className="decision-mark" aria-hidden="true">{report.decision.failed ? '!' : '✓'}</span>
      <div><strong>{report.decision.failed ? 'Review required · CI threshold exceeded' : 'No findings exceed the selected CI threshold'}</strong>
        <span>Threshold: {report.decision.threshold}. No findings does not guarantee infrastructure safety.</span>
      </div>
    </div>

    <section className="panel findings-panel">
      <div className="findings-toolbar">
        <div className="filter-tabs" role="group" aria-label="Review detail view">
          <button aria-pressed={view === 'findings'} onClick={() => setView('findings')}>Findings ({report.summary.finding_count})</button>
          <button aria-pressed={view === 'resources'} onClick={() => setView('resources')}>Resource changes ({report.summary.resource_count})</button>
        </div>
        <span className="sort-label">{view === 'findings' ? 'Highest severity first' : 'Terraform plan order'}</span>
      </div>
      <div className="severity-counts" aria-label="Finding severity counts">
        {['critical', 'high', 'medium', 'low'].map(severity => <SeverityBadge key={severity} severity={severity}> <strong>{report.summary.severity_counts[severity]}</strong></SeverityBadge>)}
      </div>
      {view === 'findings' ? <>
        <p className="findings-help">Open a finding to inspect the evidence and decide what to review next.</p>
        {report.findings.length ? <div className="ordered-findings">{orderedFindings(report.findings).map((finding, index) => <Finding key={`${finding.address}:${finding.rule_id}:${index}`} finding={finding} />)}</div>
          : <div className="empty-state"><h3>No configured rules matched.</h3><p>Review the full deployment context before approving this change.</p></div>}
      </> : children}
      <div className="panel-footnote">Policy source: deterministic severity threshold. Conftest runs separately in CI.</div>
    </section>
  </section>;
}
