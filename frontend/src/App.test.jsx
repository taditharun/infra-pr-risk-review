import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import App from './App.jsx';
import { request, download, documentationUrl } from './api.js';

vi.mock('./api.js', async importOriginal => ({ ...(await importOriginal()), request: vi.fn(), download: vi.fn() }));
const health = { status: 'ok', engine: 'deterministic', ai: { available: false, reason: 'disabled' } };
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
  await screen.findByRole('radio', { name: 'Database replacement' });
  fireEvent.click(screen.getByRole('button', { name: /Run sample review/ }));
  await screen.findByText('Review required · CI threshold exceeded');
}

describe('review workflow', () => {
  it('starts with a focused review and navigation to the architecture', async () => {
    render(<App />);
    await screen.findByRole('radio', { name: 'Database replacement' });
    expect(screen.getByRole('heading', { name: 'Review results' })).toBeTruthy();
    expect(document.querySelector('.change-counts')).toBeNull();
    expect(screen.queryByRole('button', { name: /Show built-in guidance/ })).toBeNull();
    expect(screen.queryByRole('button', { name: /Observability/ })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'How it works' }));
    expect(screen.getByRole('heading', { name: 'How InfraGuard reviews a plan' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Risk review' }));
    expect(screen.getByRole('button', { name: 'Run sample review' }).disabled).toBe(false);
  });

  it('renders ordered replacement actions, deterministic decisions and remediation', async () => {
    await analyzed();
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
    await screen.findByRole('radio', { name: 'Database replacement' });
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
    await screen.findByRole('radio', { name: 'Database replacement' });
    fireEvent.click(screen.getByRole('button', { name: /Run sample review/ }));
    expect((await screen.findByRole('alert')).textContent).toBe('API unavailable.');
    expect(screen.queryByText('[Review required]')).toBeNull();
  });

  it('blocks invalid uploaded JSON and restricts uploaded-plan AI', async () => {
    render(<App />);
    await screen.findByRole('radio', { name: 'Database replacement' });
    fireEvent.click(screen.getByRole('tab', { name: /Upload a plan/ }));
    fireEvent.change(screen.getByLabelText('Terraform plan JSON'), { target: { value: '{' } });
    fireEvent.click(screen.getByRole('button', { name: /Analyze plan/ }));
    expect((await screen.findByRole('alert')).textContent).toMatch(/valid Terraform/);
    fireEvent.change(screen.getByLabelText('Terraform plan JSON'), { target: { value: '{"resource_changes":[]}' } });
    fireEvent.click(screen.getByRole('button', { name: /Analyze plan/ }));
    await screen.findByText('[Review required]');
    expect(screen.queryByRole('button', { name: /Show built-in guidance/ })).toBeNull();
    expect(screen.getByText(/expand a finding/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Run sample review' })).toBeNull();
  });

  it('preserves duplicate plan fields so strict server validation can reject them', async () => {
    render(<App />);
    await screen.findByRole('radio', { name: 'Database replacement' });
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
    await screen.findByRole('radio', { name: 'Database replacement' });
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
    await screen.findByRole('radio', { name: 'Create before destroy' });
    fireEvent.click(screen.getByRole('button', { name: 'Run sample review' }));
    await screen.findByRole('heading', { name: 'Your review results' });
    expect(request.mock.calls.some(([path]) => path === '/scenarios/create-before-destroy')).toBe(true);
    expect(request.mock.calls.some(([path]) => path === '/explanations')).toBe(false);
  });

  it('reviews the sample selected next to the action even when health status fails', async () => {
    const original = request.getMockImplementation();
    const sample = { ...scenario, id: 'public-ssh', name: 'Internet-facing SSH' };
    request.mockImplementation(path => {
      if (path === '/health') return Promise.reject(new Error('Health status unavailable.'));
      if (path === '/scenarios') return Promise.resolve({ scenarios: [scenario, sample] });
      return original(path);
    });
    render(<App />);
    await screen.findByText('Engine status unavailable');
    expect(screen.getByRole('radio', { name: 'Internet-facing SSH' }).checked).toBe(true);
    fireEvent.click(screen.getByRole('radio', { name: 'Database replacement' }));
    expect(screen.getByRole('radio', { name: 'Database replacement' }).checked).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: 'Run sample review' }));
    await screen.findByRole('heading', { name: 'Your review results' });
    expect(request).toHaveBeenCalledWith(`/scenarios/${scenario.id}`);
    expect(document.querySelector('.review-finding summary').textContent).toContain('IG002');
  });

  it('refreshes API status from the engine status page', async () => {
    render(<App />);
    fireEvent.click(screen.getByRole('button', { name: 'Engine status' }));
    await screen.findByText('Operational');
    expect(screen.getByText('Deterministic rules')).toBeTruthy();

    const original = request.getMockImplementation();
    request.mockImplementation(path => path === '/health'
      ? Promise.reject(new Error('Offline'))
      : original(path));
    fireEvent.click(screen.getByRole('button', { name: 'Refresh status' }));
    await screen.findByText('Unavailable');
    expect(request.mock.calls.filter(([path]) => path === '/health')).toHaveLength(2);
  });

  it('recovers from a failed sample-list request without reloading the page', async () => {
    const original = request.getMockImplementation();
    request.mockImplementationOnce(() => Promise.reject(new Error('Network error.')));
    render(<App />);
    expect((await screen.findByRole('alert')).textContent).toContain('Network error.');
    expect(screen.getByRole('button', { name: 'Run sample review' }).disabled).toBe(true);
    request.mockImplementation(original);
    fireEvent.click(screen.getByRole('button', { name: 'Retry loading samples' }));
    await screen.findByRole('radio', { name: 'Database replacement' });
    expect(screen.getByRole('button', { name: 'Run sample review' }).disabled).toBe(false);
  });
});
