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

function Finding({ finding, initiallyOpen }) {
  return (
    <details className="review-finding" open={initiallyOpen}>
      <summary>
        <span className="finding-title">
          <span className="finding-labels">
            <code>{finding.rule_id}</code>
            <SeverityBadge severity={finding.severity}/>
            {finding.actions.includes('delete') && <span className="review-required">[Review required]</span>}
          </span>
          <strong>{finding.explanation}</strong>
          <code className="finding-address">{finding.address}</code>
        </span>
        <span className="finding-disclosure" aria-hidden="true">⌄</span>
      </summary>
      <div className="finding-detail">
        <div className="remediation"><strong>Suggested next step</strong><p>{finding.reviewer_action}</p></div>
        <h4>Evidence in this report</h4>
        <dl>
          <div><dt>Rule ID</dt><dd><code>{finding.rule_id}</code></dd></div>
          <div><dt>Resource type</dt><dd><code>{finding.resource_type || 'Not provided'}</code></dd></div>
          <div><dt>Planned actions</dt><dd><code>{finding.actions.join(' → ')}</code></dd></div>
          <div><dt>Severity</dt><dd>{finding.severity}</dd></div>
        </dl>
        <p className="evidence-note">These are the rule and action facts returned by the deterministic engine. Raw Terraform attribute values are excluded from the report.</p>
      </div>
    </details>
  );
}

export default function ReviewResults({ result, sourceName, children, loading = false }) {
  const [view, setView] = useState('findings');
  const heading = useRef(null);
  const report = result?.report;

  useEffect(() => {
    setView('findings');
    if (report) {
      heading.current?.focus({ preventScroll: true });
      heading.current?.scrollIntoView({ block: 'nearest' });
    }
  }, [report]);

  if (!report) {
    return <section className="panel review-empty" aria-labelledby="review-empty-heading">
      <h2 id="review-empty-heading">Review results</h2>
      <div className="empty-state" role={loading ? 'status' : undefined}>
        <span className="report-mark" aria-hidden="true">{loading ? <span className="spinner"/> : '≡'}</span>
        <h3>{loading ? 'Review in progress' : 'Waiting for a plan review'}</h3>
        <p>{loading ? 'Evaluating the proposed resource changes.' : 'Run a review to see planned changes, findings, and downloadable reports here.'}</p>
      </div>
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
  const findings = orderedFindings(report.findings);
  const highest = findings[0]?.severity;

  return <section className="panel review-results" aria-labelledby="review-results-heading">
    <div className="review-summary-top">
      <div>
        <h2 id="review-results-heading" ref={heading} tabIndex={-1}>Your review results</h2>
        <p>{sourceName} <span aria-hidden="true">·</span> {report.summary.resource_count} {report.summary.resource_count === 1 ? 'resource' : 'resources'} reviewed <span aria-hidden="true">·</span> {report.summary.finding_count} {report.summary.finding_count === 1 ? 'finding' : 'findings'}</p>
      </div>
      <div className="report-downloads" role="group" aria-label="Download risk report">
        <div className="download-actions">
          <button aria-label="Download JSON report" onClick={() => download(JSON.stringify(report, null, 2), 'json')}><span aria-hidden="true">↓</span> JSON</button>
          <button aria-label="Download Markdown report" onClick={() => download(result.markdown, 'markdown')}><span aria-hidden="true">↓</span> Markdown</button>
        </div>
        <a href="#analyze-heading">Back to plan</a>
      </div>
    </div>

    <dl className="result-metrics" aria-label="Review summary">
      <div><dt>Resources</dt><dd>{report.summary.resource_count}</dd></div>
      <div><dt>Replacements</dt><dd>{actions.replacement || 0}</dd></div>
      <div className={highest ? `metric-${highest}` : ''}><dt>Highest severity</dt><dd>{highest || 'None'}</dd></div>
    </dl>

    <div className={'decision-banner ' + (report.decision.failed ? 'decision-failed' : '')}>
      <span className="decision-mark" aria-hidden="true">{report.decision.failed ? '!' : '✓'}</span>
      <div><strong>{report.decision.failed ? 'Review required · CI threshold exceeded' : 'No findings exceed the selected CI threshold'}</strong>
        <span>Threshold: {report.decision.threshold}. No findings does not guarantee infrastructure safety.</span>
      </div>
    </div>

    <section className="findings-panel">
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
        {findings.length ? <div className="ordered-findings">{findings.map((finding, index) => <Finding key={`${finding.address}:${finding.rule_id}:${index}`} finding={finding} initiallyOpen={index === 0} />)}</div>
          : <div className="empty-state"><h3>No configured rules matched.</h3><p>Review the full deployment context before approving this change.</p></div>}
      </> : children}
      <div className="panel-footnote">Policy source: deterministic severity threshold. Conftest runs separately in CI.</div>
    </section>
    <details className="action-breakdown">
      <summary>See all planned action counts</summary>
      <dl className="change-counts" aria-label="Planned change counts">
        {changes.map(([label, count]) => <div key={label}><dt>{label}</dt><dd>{count}</dd></div>)}
      </dl>
      <p className="change-count-note">Replacements include deletion and are counted once as “Replace”.</p>
    </details>
  </section>;
}
