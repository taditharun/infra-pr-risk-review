const base = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/$/, '');

export async function request(path, options = {}) {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 45000);
  try {
    const response = await fetch(`${base}/api${path}`, {
      ...options, signal: controller.signal,
      headers: options.body ? { 'Content-Type': 'application/json' } : undefined,
    });
    if (!response.ok) {
      if (response.status === 413) throw new Error('This plan exceeds the 1 MiB upload limit.');
      if (response.status === 429) throw new Error('Request limit reached. Please try again in a minute.');
      if (response.status === 422) throw new Error('The plan is invalid or unsupported. Check the Terraform plan JSON.');
      throw new Error('The API could not complete this request. Please try again.');
    }
    return await response.json();
  } catch (error) {
    if (error.name === 'AbortError') throw new Error('The request timed out. Your deterministic report is still available.');
    if (error instanceof TypeError) throw new Error('Cannot reach the API. Check that the backend is running.');
    throw error;
  } finally { clearTimeout(timeout); }
}

export function download(content, format) {
  const url = URL.createObjectURL(new Blob([content], { type: format === 'json' ? 'application/json' : 'text/markdown' }));
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = `infraguard-report.${format === 'json' ? 'json' : 'md'}`;
  anchor.click();
  setTimeout(() => URL.revokeObjectURL(url), 0);
}

export function documentationUrl(value) {
  try {
    const url = new URL(value);
    return url.protocol === 'https:' && ['docs.aws.amazon.com', 'developer.hashicorp.com'].includes(url.hostname)
      && !url.username && !url.password && !url.port ? url.href : null;
  } catch { return null; }
}
