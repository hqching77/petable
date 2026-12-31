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
  deleteCustomHomework: (id, permanent = false) =>
    request(`/api/xuetang/homeworks/custom/${id}?permanent=${permanent ? 'true' : 'false'}`, {
      method: 'DELETE',
    }),
  reorderHomeworks: (orderedIds) =>
    request('/api/xuetang/homeworks/reorder', {
      method: 'PUT',
      body: JSON.stringify({ ordered_ids: orderedIds }),
    }),
  setHomeworkState: (hwId, status) =>
    request(`/api/xuetang/homeworks/state/${encodeURIComponent(hwId)}`, {
      method: 'PATCH',
      body: JSON.stringify({ status }),
    }),
  dismissSyncedHomework: (hwId) =>
    request(`/api/xuetang/homeworks/dismiss/${encodeURIComponent(hwId)}`, { method: 'POST' }),
  setNoticeRead: (noticeId, read = true) =>
    request(`/api/xuetang/notices/read/${encodeURIComponent(noticeId)}`, {
      method: 'POST',
      body: JSON.stringify({ read }),
    }),
  getNoticeDetail: (noticeId, course = '') =>
    request(
      `/api/xuetang/notices/detail/${encodeURIComponent(noticeId)}${
        course ? `?course=${encodeURIComponent(course)}` : ''
      }`
    ),

  // Emails
  getEmails: (importantOnly = false) =>
    request(`/api/emails?important_only=${importantOnly ? 'true' : 'false'}`),
  getEmailAdvice: (key) => request('/api/emails/advice/' + encodeURIComponent(key), { method: 'POST' }),
  approveEmailTodo: (key, title) => request('/api/emails/todo/' + encodeURIComponent(key), {
    method: 'POST',
    body: JSON.stringify({ approved: true, title }),
  }),
  getEmailPreview: (key) => request('/api/emails/preview/' + encodeURIComponent(key)),
  getEmailFolders: (email) => request('/api/emails/folders?account_email=' + encodeURIComponent(email)),
  syncEmails: (inboxOnly = false) => request(inboxOnly ? '/api/emails/sync?inbox_only=true' : '/api/emails/sync', { method: 'POST' }),
  markEmailRead: (uidKey) =>
    request(`/api/emails/read/${encodeURIComponent(uidKey)}`, { method: 'POST' }),
  moveEmailFolder: (uidKey, target_folder) =>
    request(`/api/emails/move/${encodeURIComponent(uidKey)}`, {
      method: 'POST',
      body: JSON.stringify({ target_folder, approved: true }),
    }),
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
  reorderTodos: (orderedIds) =>
    request('/api/todos/reorder', {
      method: 'PUT',
      body: JSON.stringify({ ordered_ids: orderedIds }),
    }),
  deleteTodo: (id, permanent = false) =>
    request(`/api/todos/${id}?permanent=${permanent ? 'true' : 'false'}`, { method: 'DELETE' }),

  // Calendar
  getCalendar: () => request('/api/calendar'),
  addCalendarEvent: (data) =>
    request('/api/calendar', { method: 'POST', body: JSON.stringify(data) }),
  updateCalendarEvent: (id, data) =>
    request(`/api/calendar/${id}`, { method: 'PUT', body: JSON.stringify(data) }),
  deleteCalendarEvent: (id) => request(`/api/calendar/${id}`, { method: 'DELETE' }),

  // Voice
  parseVoice: (transcript, autoCreate = true) =>
    request('/api/voice/parse', {
      method: 'POST',
      body: JSON.stringify({ transcript, auto_create: autoCreate }),
    }),

  // System Update
  getUpdateStatus: () => request('/api/system/update/status'),
  triggerUpdate: () => request('/api/system/update', { method: 'POST' }),
};
