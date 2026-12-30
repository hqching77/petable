const API_BASE = import.meta.env.VITE_API_BASE || '';

async function request(path, options = {}) {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
    ...options,
  });
  if (!res.ok) {
    const text = await res.text();
    throw new Error(text || `HTTP ${res.status}`);
  }
  return res.json();
}

export const api = {
  // AI Status
  getAiStatus: () => request('/api/ai-status'),
  sendAiReply: (data) =>
    request('/api/ai-status/reply', { method: 'POST', body: JSON.stringify(data) }),
  getAiReplies: (sessionId) =>
    request(`/api/ai-status/replies?session_id=${encodeURIComponent(sessionId)}`),

  // Xuetang
  getXuetangOverview: () => request('/api/xuetang/overview'),
  getTodayCourses: () => request('/api/xuetang/courses/today'),
  skipCourse: (course_key) =>
    request('/api/xuetang/courses/skip', { method: 'POST', body: JSON.stringify({ course_key }) }),
  unskipCourse: (course_key) =>
    request(`/api/xuetang/courses/skip/${encodeURIComponent(course_key)}`, { method: 'DELETE' }),
  addCustomHomework: (data) =>
    request('/api/xuetang/homeworks', { method: 'POST', body: JSON.stringify(data) }),
  updateCustomHomework: (id, data) =>
    request(`/api/xuetang/homeworks/custom/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  deleteCustomHomework: (id) =>
    request(`/api/xuetang/homeworks/custom/${id}`, { method: 'DELETE' }),
  dismissSyncedHomework: (hwId) =>
    request(`/api/xuetang/homeworks/dismiss/${encodeURIComponent(hwId)}`, { method: 'POST' }),

  // Emails
  getEmails: (importantOnly = true) =>
    request(`/api/emails?important_only=${importantOnly ? 'true' : 'false'}`),
  syncEmails: () => request('/api/emails/sync', { method: 'POST' }),
  getEmailAccounts: () => request('/api/email/accounts'),
  addEmailAccount: (data) =>
    request('/api/email/accounts', { method: 'POST', body: JSON.stringify(data) }),
  deleteEmailAccount: (id) =>
    request(`/api/email/accounts/${id}`, { method: 'DELETE' }),
  testEmailAccount: (data) =>
    request('/api/email/accounts/test', { method: 'POST', body: JSON.stringify(data) }),
  testSavedEmailAccount: (id) =>
    request(`/api/email/accounts/${id}/test`, { method: 'POST' }),

  // Todos
  getTodos: () => request('/api/todos'),
  addTodo: (data) => request('/api/todos', { method: 'POST', body: JSON.stringify(data) }),
  updateTodo: (id, data) =>
    request(`/api/todos/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  deleteTodo: (id) => request(`/api/todos/${id}`, { method: 'DELETE' }),

  // Calendar
  getCalendar: () => request('/api/calendar'),
  addCalendarEvent: (data) =>
    request('/api/calendar', { method: 'POST', body: JSON.stringify(data) }),
  deleteCalendarEvent: (id) => request(`/api/calendar/${id}`, { method: 'DELETE' }),

  // Voice
  parseVoice: (transcript, autoCreate = true) =>
    request('/api/voice/parse', {
      method: 'POST',
      body: JSON.stringify({ transcript, auto_create: autoCreate }),
    }),
};
