import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import ReviewResults, { orderedFindings } from './ReviewResults.jsx';

const finding = (severity, rule_id) => ({
  severity, rule_id, address: 'aws_s3_bucket.synthetic', resource_type: 'aws_s3_bucket',
  actions: ['create', 'delete'], explanation: `${severity} evidence for ${rule_id}`,
  reviewer_action: 'Verify a tested restore before approving the replacement.',
});

const findings = [finding('low', 'L'), finding('high', 'H'), finding('critical', 'C'), finding('medium', 'M')];
const result = {
  report: {
    summary: { resource_count: 7, finding_count: 4, actions: { creation: 2, modification: 3, deletion: 1, replacement: 1 }, severity_counts: { critical: 1, high: 1, medium: 1, low: 1 } },
    findings, decision: { source: 'deterministic', threshold: 'high', failed: true },
  },
  markdown: '# Synthetic report',
};

describe('report presentation', () => {
  it('sorts highest severity first without mutating the report and preserves equal-severity order', () => {
    const input = Object.freeze([...findings, finding('high', 'H2')]);
    expect(orderedFindings(input).map(item => item.rule_id)).toEqual(['C', 'H', 'H2', 'M', 'L']);
    expect(input.map(item => item.rule_id)).toEqual(['L', 'H', 'C', 'M', 'H2']);
  });

  it('uses report action/severity counts and presents findings in severity order', () => {
    render(<ReviewResults result={result} sourceName="Synthetic sample" />);
    const counts = [...document.querySelectorAll('.change-counts > div')].map(item => item.textContent);
    expect(counts).toEqual(['Create2', 'Update3', 'Delete1', 'Replace1', 'No-op0']);
    expect([...document.querySelectorAll('.severity-counts strong')].map(item => item.textContent)).toEqual(['1', '1', '1', '1']);
    expect([...document.querySelectorAll('.finding-title strong')].map(item => item.textContent)).toEqual([
      'critical evidence for C', 'high evidence for H', 'medium evidence for M', 'low evidence for L',
    ]);
    expect(screen.getByText(/7 resources reviewed/)).toBeTruthy();
    expect(screen.getByText(/Replacements include deletion/)).toBeTruthy();
  });

  it('opens native finding disclosures with the rule, actions, evidence and next step', () => {
    render(<ReviewResults result={result} sourceName="Synthetic sample" />);
    const disclosure = document.querySelector('.review-finding');
    expect(disclosure.open).toBe(false);
    fireEvent.click(disclosure.querySelector('summary'));
    expect(disclosure.open).toBe(true);
    expect(disclosure.textContent).toContain('Rule IDC');
    expect(disclosure.textContent).toContain('Planned actionscreate → delete');
    expect(disclosure.textContent).toContain('Suggested next step');
    expect(disclosure.textContent).toContain('Verify a tested restore');
    fireEvent.click(disclosure.querySelector('summary'));
    expect(disclosure.open).toBe(false);
  });

  it('moves focus to the completed results heading', () => {
    render(<ReviewResults result={result} sourceName="Synthetic sample" />);
    expect(document.activeElement).toBe(screen.getByRole('heading', { name: 'Your review results' }));
  });

  it('keeps the existing resource view available', () => {
    render(<ReviewResults result={result} sourceName="Synthetic sample"><div>Existing resource inspection</div></ReviewResults>);
    fireEvent.click(screen.getByRole('button', { name: 'Resource changes (7)' }));
    expect(screen.getByText('Existing resource inspection')).toBeTruthy();
    expect(document.querySelector('.ordered-findings')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Findings (4)' }));
    expect(document.querySelectorAll('.review-finding').length).toBe(4);
  });

  it('does not equate an empty findings list with safety', () => {
    const empty = { report: { ...result.report, findings: [], summary: { resource_count: 0, finding_count: 0, actions: {}, severity_counts: { critical: 0, high: 0, medium: 0, low: 0 } }, decision: { source: 'deterministic', threshold: 'high', failed: false } } };
    render(<ReviewResults result={empty} sourceName="Empty sample" />);
    expect(screen.getByText('No configured rules matched.')).toBeTruthy();
    expect(screen.getByText(/No findings does not guarantee/)).toBeTruthy();
    expect([...document.querySelectorAll('.change-counts dd')].every(item => item.textContent === '0')).toBe(true);
  });
});
