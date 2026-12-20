const BASE_URL = (import.meta.env.VITE_API_BASE_URL || '/api').replace(/\/$/, '');

export class ApiError extends Error {
  constructor(message, status, code, details) {
    super(message);
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

function getAuthHeaders(session) {
  const headers = { 'Content-Type': 'application/json' };
  if (session?.idToken) {
    headers.Authorization = `Bearer ${session.idToken}`;
  } else if (session?.is_demo && session?.role) {
    // Strictly sent only for verified DEMO sessions (backend ignores/rejects in PRODUCTION).
    headers['X-Demo-Role'] = session.role;
    if (session.user_id) headers['X-Demo-User-Id'] = session.user_id;
    if (session.name) headers['X-Demo-User-Name'] = session.name;
  }
  return headers;
}

export async function apiRequest(path, { method = 'GET', body, session } = {}) {
  const url = `${BASE_URL}${path.startsWith('/') ? path : `/${path}`}`;
  const response = await fetch(url, {
    method,
    headers: getAuthHeaders(session),
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });

  let payload = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }

  if (!response.ok) {
    throw new ApiError(
      payload?.message || `Request failed (${response.status})`,
      response.status,
      payload?.error || 'REQUEST_FAILED',
      payload?.details
    );
  }
  return payload;
}

export function createApiClient(session) {
  return {
    getSystemStatus: (probe = false) =>
      apiRequest(`/system/status${probe ? '?probe=true' : ''}`, { session }),
    getMe: () => apiRequest('/auth/me', { session }),
    getDashboard: () => apiRequest('/dashboard', { session }),

    // Donations
    listDonations: (params = {}) => {
      const q = new URLSearchParams(params).toString();
      return apiRequest(`/donations${q ? `?${q}` : ''}`, { session });
    },
    getDonation: (id) => apiRequest(`/donations/${id}`, { session }),
    createDonation: (data) => apiRequest('/donations', { method: 'POST', body: data, session }),
    updateDonation: (id, data) => apiRequest(`/donations/${id}`, { method: 'PUT', body: data, session }),

    // Inventory & Collection Points
    listInventory: () => apiRequest('/inventory', { session }),
    listCollectionPoints: () => apiRequest('/collection-points', { session }),
    createCollectionPoint: (data) => apiRequest('/collection-points', { method: 'POST', body: data, session }),
    updateCollectionPoint: (id, data) => apiRequest(`/collection-points/${id}`, { method: 'PUT', body: data, session }),

    // Shelters & Requests
    listShelters: () => apiRequest('/shelters', { session }),
    createShelter: (data) => apiRequest('/shelters', { method: 'POST', body: data, session }),
    updateShelter: (id, data) => apiRequest(`/shelters/${id}`, { method: 'PUT', body: data, session }),
    listRequests: (params = {}) => {
      const q = new URLSearchParams(params).toString();
      return apiRequest(`/requests${q ? `?${q}` : ''}`, { session });
    },
    createRequest: (data) => apiRequest('/requests', { method: 'POST', body: data, session }),
    updateRequest: (id, data) => apiRequest(`/requests/${id}`, { method: 'PUT', body: data, session }),
    reconfirmRequest: (id, data = {}) => apiRequest(`/requests/${id}/reconfirm`, { method: 'POST', body: data, session }),

    // WarmMatch & NeedFresh & RouteWise
    runNeedFresh: () => apiRequest('/needfresh/run', { method: 'POST', body: {}, session }),
    runWarmMatch: (weights) => apiRequest('/warmmatch/run', { method: 'POST', body: weights ? { weights } : {}, session }),
    listAllocations: () => apiRequest('/allocations', { session }),
    approveAllocation: (data) => apiRequest('/allocations/approve', { method: 'POST', body: data, session }),
    rejectAllocation: (data) => apiRequest('/allocations/reject', { method: 'POST', body: data, session }),
    getRouteWise: (radiusKm = 10) => apiRequest(`/routewise?radius_km=${radiusKm}`, { session }),

    // Deliveries & Proof of Warmth
    listDeliveries: (params = {}) => {
      const q = new URLSearchParams(params).toString();
      return apiRequest(`/deliveries${q ? `?${q}` : ''}`, { session });
    },
    getDelivery: (id) => apiRequest(`/deliveries/${id}`, { session }),
    createDelivery: (data) => apiRequest('/deliveries', { method: 'POST', body: data, session }),
    acceptDelivery: (id, data = {}) => apiRequest(`/deliveries/${id}/accept`, { method: 'POST', body: data, session }),
    updateDeliveryStatus: (id, data) => apiRequest(`/deliveries/${id}/status`, { method: 'POST', body: data, session }),
    verifyDelivery: (id, data) => apiRequest(`/deliveries/${id}/verify`, { method: 'POST', body: data, session }),
    getEvidenceUploadUrl: (id, data) => apiRequest(`/deliveries/${id}/evidence-url`, { method: 'POST', body: data, session }),

    // Reports, Audit & Settings
    getReportsSummary: () => apiRequest('/reports/summary', { session }),
    listAuditLogs: (limit = 60) => apiRequest(`/audit-logs?limit=${limit}`, { session }),
    getSettings: (probe = false) =>
      apiRequest(`/settings${probe ? '?probe=true' : ''}`, { session }),
    updateSettings: (data) => apiRequest('/settings', { method: 'PUT', body: data, session }),
  };
}
