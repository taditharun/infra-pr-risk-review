import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import App from './App.jsx';
import { request, download, documentationUrl } from './api.js';

vi.mock('./api.js', async importOriginal => ({ ...(await importOriginal()), request: vi.fn(), download: vi.fn() }));
const health = { ai: { available: false, reason: 'disabled' } };
const scenario = { id: 'database-replacement', name: 'Database replacement', category: 'Data protection', description: 'Synthetic replacement.' };
const report = {
  schema_version: '1.0',
  summary: { resource_count: 1, finding_count: 1, actions: { replacement: 1 }, severity_counts: { low: 0, medium: 0, high: 1, critical: 0 } },
  resources: [{ address: 'aws_db_instance.analytics', resource_type: 'aws_db_instance', actions: ['delete', 'create'], change_type: 'replacement' }],
  findings: [{ address: 'aws_db_instance.analytics', resource_type: 'aws_db_instance', actions: ['delete', 'create'], rule_id: 'IG002', severity: 'high', explanation: 'Replacement includes deletion.', reviewer_action: 'Review backups before approval.' }],
  decision: { source: 'deterministic', threshold: 'high', failed: true },
};

beforeEach(() => {
  request.mockImplementation(async path => {
    if (path === '/scenarios') return { scenarios: [scenario] };
    if (path === '/health') return health;
    if (path.startsWith('/scenarios/')) return { plan: { resource_changes: [] } };
    if (path === '/analyze') return { report, markdown: '# Deterministic report', ai: health.ai };
    if (path === '/explanations') return { advisory: {
      status: 'fallback', source: 'bundled_rules', reason: 'disabled',
      evidence_trace: { retrieved_material: [], model_inference: 'none', evidence_missing: true }, items: [],
    }, ai: health.ai };
    throw new Error('Unexpected path');
  });
});

async function analyzed() {
  render(<App />);
  await screen.findByRole('heading', { name: 'Database replacement' });
  fireEvent.click(screen.getByRole('button', { name: /Run sample review/ }));
  await screen.findByText('Review required · CI threshold exceeded');
}

describe('review workflow', () => {
  it('shows empty counts and honest AI and telemetry status before analysis', async () => {
    render(<App />);
    await screen.findByRole('heading', { name: 'Database replacement' });
    expect(screen.getByText('One sample. Clear next steps.')).toBeTruthy();
    expect(document.querySelector('.change-counts')).toBeNull();
    expect(screen.getByText('Unavailable')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /Observability/ }));
    expect(screen.getByText('NOT CONNECTED')).toBeTruthy();
    expect(screen.queryByText(/99.9%/)).toBeNull();
  });

  it('renders ordered replacement actions, deterministic decisions and remediation', async () => {
    await analyzed();
    fireEvent.click(document.querySelector('.review-finding summary'));
    expect(document.querySelector('.review-finding').open).toBe(true);
    expect(screen.getAllByText('delete → create').length).toBeGreaterThan(0);
    expect(screen.getByText('[Review required]')).toBeTruthy();
    expect(screen.getByText('Review backups before approval.')).toBeTruthy();
    expect(screen.getByText('Replacement includes deletion.')).toBeTruthy();
    expect(screen.getByText(/Conftest runs separately/)).toBeTruthy();
  });

  it('downloads the canonical JSON and server-rendered Markdown', async () => {
    await analyzed();
    fireEvent.click(screen.getByRole('button', { name: 'Download JSON report' }));
    expect(JSON.parse(download.mock.calls[0][0])).toEqual(report);
    fireEvent.click(screen.getByRole('button', { name: 'Download Markdown report' }));
    expect(download).toHaveBeenLastCalledWith('# Deterministic report', 'markdown');
  });

  it('filters and searches resource findings', async () => {
    await analyzed();
    fireEvent.click(screen.getByRole('button', { name: 'Resource changes (1)' }));
    fireEvent.change(screen.getByRole('textbox', { name: 'Search resources' }), { target: { value: 'missing' } });
    expect(screen.getByText('No matching resources')).toBeTruthy();
    fireEvent.change(screen.getByRole('textbox', { name: 'Search resources' }), { target: { value: '' } });
    fireEvent.click(screen.getByRole('button', { name: 'Medium', exact: true }));
    expect(screen.getByText('No matching resources')).toBeTruthy();
  });

  it('clears stale results when the plan source or threshold changes', async () => {
    await analyzed();
    fireEvent.change(screen.getByRole('combobox', { name: 'Fail on' }), { target: { value: 'critical' } });
    expect(screen.queryByText('[Review required]')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Download JSON report' })).toBeNull();
  });

  it('displays loading until analysis resolves and prevents duplicate submissions', async () => {
    const original = request.getMockImplementation();
    let resolve;
    request.mockImplementation(path => path === '/analyze' ? new Promise(done => { resolve = done; }) : original(path));
    render(<App />);
    await screen.findByRole('heading', { name: 'Database replacement' });
    fireEvent.click(screen.getByRole('button', { name: /Run sample review/ }));
    const button = await screen.findByRole('button', { name: /Running review/ });
    expect(button.disabled).toBe(true);
    resolve({ report, markdown: 'report' });
    await screen.findByText('[Review required]');
  });

  it('shows API failures with no success report', async () => {
    const original = request.getMockImplementation();
    request.mockImplementation(path => path === '/analyze' ? Promise.reject(new Error('API unavailable.')) : original(path));
    render(<App />);
    await screen.findByRole('heading', { name: 'Database replacement' });
    fireEvent.click(screen.getByRole('button', { name: /Run sample review/ }));
    expect((await screen.findByRole('alert')).textContent).toBe('API unavailable.');
    expect(screen.queryByText('[Review required]')).toBeNull();
  });

  it('blocks invalid uploaded JSON and restricts uploaded-plan AI', async () => {
    render(<App />);
    await screen.findByRole('heading', { name: 'Database replacement' });
    fireEvent.click(screen.getByRole('tab', { name: /Upload a plan/ }));
    fireEvent.change(screen.getByLabelText('Terraform plan JSON'), { target: { value: '{' } });
    fireEvent.click(screen.getByRole('button', { name: /Analyze plan/ }));
    expect((await screen.findByRole('alert')).textContent).toMatch(/valid Terraform/);
    fireEvent.change(screen.getByLabelText('Terraform plan JSON'), { target: { value: '{"resource_changes":[]}' } });
    fireEvent.click(screen.getByRole('button', { name: /Analyze plan/ }));
    await screen.findByText('[Review required]');
    expect(screen.getByRole('button', { name: /Show built-in guidance/ }).disabled).toBe(true);
    expect(screen.getByText(/AI explanations for uploaded plans are disabled/)).toBeTruthy();
  });

  it('preserves duplicate plan fields so strict server validation can reject them', async () => {
    render(<App />);
    await screen.findByRole('heading', { name: 'Database replacement' });
    fireEvent.click(screen.getByRole('tab', { name: /Upload a plan/ }));
    const raw = '{"resource_changes":[],"resource_changes":[{"delete":"do not hide"}]}';
    fireEvent.change(screen.getByLabelText('Terraform plan JSON'), { target: { value: raw } });
    fireEvent.click(screen.getByRole('button', { name: /Analyze plan/ }));
    await screen.findByText('[Review required]');
    const call = request.mock.calls.find(([path]) => path === '/analyze');
    expect(call[1].body).toBe('{"plan":' + raw + ',"threshold":"high"}');
  });

  it('marks fallback guidance honestly and keeps the deterministic report', async () => {
    await analyzed();
    fireEvent.click(screen.getByRole('button', { name: /Show built-in guidance/ }));
    await screen.findByText('Built-in fallback · evidence missing');
    expect(request).toHaveBeenCalledWith('/explanations', { method: 'POST', body: '{"scenario_id":"database-replacement"}' });
    expect(screen.getByText('Evidence missing: no retrieved documents were used.')).toBeTruthy();
    expect(screen.getByText('[Review required]')).toBeTruthy();
  });

  it('labels the bundled offline sample and says no model or retrieval ran', async () => {
    const original = request.getMockImplementation();
    request.mockImplementation(path => path === '/explanations' ? Promise.resolve({
      ai: health.ai,
      advisory: {
        status: 'saved', source: 'saved_sample', reason: 'disabled',
        evidence_trace: {
          retrieved_material: [], model_inference: 'none', evidence_missing: true,
          note: 'Saved offline guidance. No document retrieval or live Gemini call was performed.',
        },
        items: [],
      },
    }) : original(path));
    await analyzed();
    fireEvent.click(screen.getByRole('button', { name: /Show built-in guidance/ }));
    await screen.findByText('Saved sample · offline only');
    expect(screen.getByText(/Model inference: No model inference occurred/)).toBeTruthy();
    expect(screen.getByText(/No document retrieval or live Gemini call/)).toBeTruthy();
  });

  it('renders only approved documentation citation links and escapes HTML', async () => {
    const original = request.getMockImplementation();
    request.mockImplementation(path => path === '/explanations' ? Promise.resolve({ ai: health.ai, advisory: {
      status: 'generated', source: 'retrieved_material',
      evidence_trace: { retrieved_material: [{ url: 'https://docs.aws.amazon.com/test' }], model_inference: 'selected_vetted_statement_ids_only', evidence_missing: false },
      items: [{ rule_id: 'IG002', explanations: [{ text: '<script>bad()</script>', citation: { url: 'https://docs.aws.amazon.com/test', title: 'AWS guidance' } }], impacts: [], remediations: [] }],
    } }) : original(path));
    await analyzed();
    fireEvent.click(screen.getByRole('button', { name: /Show built-in guidance/ }));
    expect((await screen.findByRole('link', { name: /AWS guidance/ })).href).toBe('https://docs.aws.amazon.com/test');
    expect(screen.getByText(/Gemini selected vetted statement IDs only/)).toBeTruthy();
    expect(screen.getByText('<script>bad()</script>')).toBeTruthy();
    expect(document.querySelector('script')).toBeNull();
    expect(documentationUrl('javascript:alert(1)')).toBeNull();
    expect(documentationUrl('https://docs.aws.amazon.com.evil.test/x')).toBeNull();
  });

  it('toggles themes and stores only the preference', async () => {
    render(<App />);
    fireEvent.click(screen.getByRole('button', { name: 'Switch to light mode' }));
    await waitFor(() => expect(document.documentElement.dataset.theme).toBe('light'));
    expect(Object.keys(localStorage)).toEqual(['infraguard-theme']);
  });

  it('supports arrow, Home and End keys between the source tabs', async () => {
    render(<App />);
    await screen.findByRole('heading', { name: 'Database replacement' });
    const samples = screen.getByRole('tab', { name: /Sample scenarios/ });
    const upload = screen.getByRole('tab', { name: /Upload a plan/ });
    samples.focus();
    fireEvent.keyDown(samples, { key: 'ArrowRight' });
    expect(document.activeElement).toBe(upload);
    expect(upload.getAttribute('aria-selected')).toBe('true');
    fireEvent.keyDown(upload, { key: 'Home' });
    expect(document.activeElement).toBe(samples);
    fireEvent.keyDown(samples, { key: 'End' });
    expect(document.activeElement).toBe(upload);
  });

  it('runs the default deletion sample with one click and makes no explanation request', async () => {
    const original = request.getMockImplementation();
    const sample = { ...scenario, id: 'create-before-destroy', name: 'Create before destroy' };
    request.mockImplementation(path => path === '/scenarios' ? Promise.resolve({ scenarios: [scenario, sample] }) : original(path));
    render(<App />);
    await screen.findByRole('heading', { name: 'Create before destroy' });
    fireEvent.click(screen.getByRole('button', { name: 'Run sample review' }));
    await screen.findByRole('heading', { name: 'Your review results' });
    expect(request.mock.calls.some(([path]) => path === '/scenarios/create-before-destroy')).toBe(true);
    expect(request.mock.calls.some(([path]) => path === '/explanations')).toBe(false);
  });
});
