import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  BookOpen,
  Calendar as CalendarIcon,
  CheckCircle2,
  Circle,
  Cpu,
  EyeOff,
  GraduationCap,
  Mail,
  Maximize2,
  Mic,
  MicOff,
  Minimize2,
  Plus,
  RefreshCw,
  Send,
  Settings,
  Trash2,
  X,
} from 'lucide-react';
import { api } from './api';

const COURSE_PALETTE = [
  { color: '#818cf8', bg: 'rgba(129, 140, 248, 0.12)' },
  { color: '#34d399', bg: 'rgba(52, 211, 153, 0.12)' },
  { color: '#f472b6', bg: 'rgba(244, 114, 182, 0.12)' },
  { color: '#fbbf24', bg: 'rgba(251, 191, 36, 0.12)' },
  { color: '#38bdf8', bg: 'rgba(56, 189, 248, 0.12)' },
  { color: '#a78bfa', bg: 'rgba(167, 139, 250, 0.12)' },
];

function courseStyle(name) {
  let hash = 0;
  for (let i = 0; i < (name || '').length; i++) {
    hash = (hash * 31 + name.charCodeAt(i)) >>> 0;
  }
  const p = COURSE_PALETTE[hash % COURSE_PALETTE.length];
  return { '--course-color': p.color, '--course-bg': p.bg };
}

export default function App() {
  const [now, setNow] = useState(new Date());
  const [aiStatus, setAiStatus] = useState({ agents: [], source: 'local' });
  const [courses, setCourses] = useState({ ok: true, courses: [], error: null });
  const [xuetang, setXuetang] = useState({ ok: true, homeworks: [], notifications: [], error: null });
  const [xtTab, setXtTab] = useState('hw');

  const [emails, setEmails] = useState([]);
  const [importantOnly, setImportantOnly] = useState(true);
  const [syncingEmails, setSyncingEmails] = useState(false);
  const [emailSyncErrors, setEmailSyncErrors] = useState([]);
  const [accountTestMsg, setAccountTestMsg] = useState(null);
  const [testingAccount, setTestingAccount] = useState(false);

  const [todos, setTodos] = useState([]);
  const [newTodo, setNewTodo] = useState('');

  const [events, setEvents] = useState([]);
  const [showEventForm, setShowEventForm] = useState(false);
  const [newEvent, setNewEvent] = useState({ title: '', start_time: '', location: '' });

  const [showHwForm, setShowHwForm] = useState(false);
  const [newHw, setNewHw] = useState({ course: '', title: '', deadline: '' });

  const [showVoice, setShowVoice] = useState(false);
  const [selectedSession, setSelectedSession] = useState(null);
  const [showSettings, setShowSettings] = useState(false);
  const [isFullscreen, setIsFullscreen] = useState(false);

  useEffect(() => {
    const onFsChange = () => setIsFullscreen(Boolean(document.fullscreenElement));
    document.addEventListener('fullscreenchange', onFsChange);
    return () => document.removeEventListener('fullscreenchange', onFsChange);
  }, []);

  const toggleFullscreen = async () => {
    try {
      if (!document.fullscreenElement) {
        await document.documentElement.requestFullscreen?.();
      } else {
        await document.exitFullscreen?.();
      }
    } catch {
      // Ignore if browser restricts fullscreen (e.g., iOS Safari requires Add to Home Screen)
    }
  };
  const [accounts, setAccounts] = useState([]);
  const [newAccount, setNewAccount] = useState({
    label: '',
    email: '',
    imap_host: '',
    imap_port: 993,
    username: '',
    password: '',
  });

  // Live clock
  useEffect(() => {
    const id = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(id);
  }, []);

  const loadAll = useCallback(async () => {
    try {
      const [ai, td, cal, em, xt, cs] = await Promise.allSettled([
        api.getAiStatus(),
        api.getTodos(),
        api.getCalendar(),
        api.getEmails(importantOnly),
        api.getXuetangOverview(),
        api.getTodayCourses(),
      ]);
      if (ai.status === 'fulfilled') setAiStatus(ai.value);
      if (td.status === 'fulfilled') setTodos(td.value.todos || []);
      if (cal.status === 'fulfilled') setEvents(cal.value.events || []);
      if (em.status === 'fulfilled') setEmails(em.value.emails || []);
      if (xt.status === 'fulfilled') setXuetang(xt.value);
      if (cs.status === 'fulfilled') setCourses(cs.value);
    } catch (e) {
      console.error(e);
    }
  }, [importantOnly]);

  useEffect(() => {
    loadAll();
    const aiTimer = setInterval(() => {
      api.getAiStatus().then(setAiStatus).catch(() => {});
    }, 15000);
    return () => clearInterval(aiTimer);
  }, [loadAll]);

  useEffect(() => {
    api.getEmails(importantOnly).then((r) => setEmails(r.emails || [])).catch(() => {});
  }, [importantOnly]);

  const handleSyncEmails = async () => {
    setSyncingEmails(true);
    setEmailSyncErrors([]);
    try {
      const syncRes = await api.syncEmails();
      if (syncRes.errors?.length) {
        setEmailSyncErrors(syncRes.errors);
      }
      const res = await api.getEmails(importantOnly);
      setEmails(res.emails || []);
    } catch (err) {
      setEmailSyncErrors([err.message]);
    } finally {
      setSyncingEmails(false);
    }
  };

  // Todos
  const handleAddTodo = async (e) => {
    e.preventDefault();
    if (!newTodo.trim()) return;
    await api.addTodo({ title: newTodo.trim() });
    setNewTodo('');
    const res = await api.getTodos();
    setTodos(res.todos || []);
  };

  const toggleTodo = async (t) => {
    await api.updateTodo(t.id, { done: !t.done });
    const res = await api.getTodos();
    setTodos(res.todos || []);
  };

  const removeTodo = async (id) => {
    await api.deleteTodo(id);
    setTodos((prev) => prev.filter((t) => t.id !== id));
  };

  // Calendar
  const handleAddEvent = async (e) => {
    e.preventDefault();
    if (!newEvent.title.trim() || !newEvent.start_time) return;
    await api.addCalendarEvent(newEvent);
    setNewEvent({ title: '', start_time: '', location: '' });
    setShowEventForm(false);
    const res = await api.getCalendar();
    setEvents(res.events || []);
  };

  const removeEvent = async (id) => {
    await api.deleteCalendarEvent(id);
    setEvents((prev) => prev.filter((ev) => ev.id !== id));
  };

  // Homework
  const handleAddHw = async (e) => {
    e.preventDefault();
    if (!newHw.title.trim() || !newHw.course.trim()) return;
    await api.addCustomHomework(newHw);
    setNewHw({ course: '', title: '', deadline: '' });
    setShowHwForm(false);
    const res = await api.getXuetangOverview();
    setXuetang(res);
  };

  const toggleCustomHw = async (hw) => {
    if (hw.source !== 'custom') return;
    await api.updateCustomHomework(hw.custom_id, { done: !hw.done });
    const res = await api.getXuetangOverview();
    setXuetang(res);
  };

  const removeHw = async (hw) => {
    if (hw.source === 'custom') {
      await api.deleteCustomHomework(hw.custom_id);
    } else {
      await api.dismissSyncedHomework(hw.id);
    }
    const res = await api.getXuetangOverview();
    setXuetang(res);
  };

  const toggleSkipCourse = async (c) => {
    if (c.skipped) {
      await api.unskipCourse(c.course_key);
    } else {
      await api.skipCourse(c.course_key);
    }
    const res = await api.getTodayCourses();
    setCourses(res);
  };

  // Email accounts modal
  const openSettings = async () => {
    setShowSettings(true);
    setAccountTestMsg(null);
    const res = await api.getEmailAccounts();
    setAccounts(res.accounts || []);
  };

  const handleTestNewAccount = async () => {
    if (!newAccount.imap_host || !newAccount.username || !newAccount.password) {
      setAccountTestMsg({ ok: false, text: 'Fill in IMAP Host, Username, and Password first.' });
      return;
    }
    setTestingAccount(true);
    setAccountTestMsg(null);
    try {
      const res = await api.testEmailAccount({
        ...newAccount,
        label: newAccount.label || 'test',
        email: newAccount.email || newAccount.username,
        imap_port: Number(newAccount.imap_port) || 993,
      });
      setAccountTestMsg({ ok: res.ok, text: res.message });
    } catch (err) {
      setAccountTestMsg({ ok: false, text: err.message });
    } finally {
      setTestingAccount(false);
    }
  };

  const handleTestSavedAccount = async (acc) => {
    setTestingAccount(true);
    setAccountTestMsg(null);
    try {
      const res = await api.testSavedEmailAccount(acc.id);
      setAccountTestMsg({ ok: res.ok, text: `${acc.email}: ${res.message}` });
    } catch (err) {
      setAccountTestMsg({ ok: false, text: `${acc.email}: ${err.message}` });
    } finally {
      setTestingAccount(false);
    }
  };

  const handleAddAccount = async (e) => {
    e.preventDefault();
    await api.addEmailAccount({
      ...newAccount,
      imap_port: Number(newAccount.imap_port) || 993,
    });
    setNewAccount({ label: '', email: '', imap_host: '', imap_port: 993, username: '', password: '' });
    const res = await api.getEmailAccounts();
    setAccounts(res.accounts || []);
  };

  const handleDeleteAccount = async (id) => {
    await api.deleteEmailAccount(id);
    setAccounts((prev) => prev.filter((a) => a.id !== id));
  };

  return (
    <div className="app">
      {/* Top Bar */}
      <header className="topbar">
        <div className="brand-clock">
          <span className="brand">petable</span>
          <span className="clock">
            {now.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
          </span>
          <span className="date-str">
            {now.toLocaleDateString([], { weekday: 'short', month: 'short', day: 'numeric' })}
          </span>
        </div>

        {/* AI Status Strip (clickable sessions with directory/session name + first sentence of AI reply) */}
        <div className="ai-strip">
          {(aiStatus.sessions?.length ? aiStatus.sessions.slice(0, 4) : (aiStatus.agents || []).map((ag) => ({
            id: ag.id,
            agent: ag.name,
            display_name: ag.name,
            status: ag.status,
            summary: ag.last_task || ag.status,
            full_reply: ag.last_task || 'No reply yet.',
            directory: '',
          }))).map((s) => (
            <button
              className="ai-pill clickable"
              key={s.id}
              onClick={() => setSelectedSession(s)}
              title={`${s.agent} (${s.directory || s.display_name}): ${s.summary}`}
            >
              <span className={`dot ${s.status}`} />
              <Cpu size={14} />
              <strong>{s.display_name}</strong>
              <span className="ai-task">{s.summary}</span>
            </button>
          ))}
        </div>

        <div className="topbar-actions">
          <button className="btn btn-voice" onClick={() => setShowVoice(true)}>
            <Mic size={16} /> Voice Add
          </button>
          <button className="btn" onClick={toggleFullscreen} title={isFullscreen ? 'Exit fullscreen' : 'Fullscreen'}>
            {isFullscreen ? <Minimize2 size={15} /> : <Maximize2 size={15} />}
          </button>
          <button className="btn" onClick={loadAll} title="Refresh all">
            <RefreshCw size={15} />
          </button>
          <button className="btn" onClick={openSettings} title="Email accounts & settings">
            <Settings size={15} />
          </button>
        </div>
      </header>

      {/* Main Dashboard Grid */}
      <main className="grid">
        {/* 1. Today's Courses */}
        <section className="card">
          <div className="card-header">
            <div className="card-title">
              <GraduationCap size={18} /> Today&apos;s Courses
            </div>
            <span className="badge">{courses.courses?.length || 0}</span>
          </div>
          <div className="card-body">
            {!courses.ok && courses.error && (
              <div className="error-box">
                xt-cli: {courses.error.message || courses.error.code}
              </div>
            )}
            {courses.courses?.length ? (
              courses.courses.map((c, idx) => (
                <div
                  className={`course-item ${c.skipped ? 'skipped' : ''}`}
                  style={courseStyle(c.course)}
                  key={c.course_key || idx}
                >
                  <div className="course-time">
                    <div>{c.start_time || '--:--'}</div>
                    {c.end_time && <div style={{ opacity: 0.7 }}>{c.end_time}</div>}
                  </div>
                  <div className="item-main">
                    <div className="item-title">{c.course}</div>
                    <div className="item-meta">
                      {c.room && <span>@ {c.room}</span>}
                      {c.skipped && <span className="badge">Not going</span>}
                      {!c.skipped && c.status && <span className="badge">{c.status}</span>}
                    </div>
                  </div>
                  <button
                    className="btn-icon"
                    onClick={() => toggleSkipCourse(c)}
                    title={c.skipped ? 'Mark as going' : 'Mark as not going'}
                  >
                    <EyeOff size={15} />
                  </button>
                </div>
              ))
            ) : (
              <div className="empty">No courses scheduled for today.</div>
            )}
          </div>
        </section>

        {/* 2. 网络学堂 Homework & Notifications */}
        <section className="card">
          <div className="card-header">
            <div className="card-title">
              <BookOpen size={18} /> 网络学堂
            </div>
            <div className="tabs">
              <button className={`tab ${xtTab === 'hw' ? 'active' : ''}`} onClick={() => setXtTab('hw')}>
                HW ({xuetang.homeworks?.length || 0})
              </button>
              <button className={`tab ${xtTab === 'notice' ? 'active' : ''}`} onClick={() => setXtTab('notice')}>
                Notices ({xuetang.notifications?.length || 0})
              </button>
              {xtTab === 'hw' && (
                <button className="btn-icon" onClick={() => setShowHwForm((v) => !v)} title="Add homework">
                  <Plus size={16} />
                </button>
              )}
            </div>
          </div>

          {xtTab === 'hw' && showHwForm && (
            <form className="stack-form" onSubmit={handleAddHw}>
              <input
                placeholder="Course name"
                value={newHw.course}
                onChange={(e) => setNewHw({ ...newHw, course: e.target.value })}
                required
              />
              <input
                placeholder="Homework title"
                value={newHw.title}
                onChange={(e) => setNewHw({ ...newHw, title: e.target.value })}
                required
              />
              <input
                type="datetime-local"
                value={newHw.deadline}
                onChange={(e) => setNewHw({ ...newHw, deadline: e.target.value })}
              />
              <button className="btn btn-primary" type="submit">Add Homework</button>
            </form>
          )}

          <div className="card-body">
            {!xuetang.ok && xuetang.error && (
              <div className="error-box">
                xt-cli: {xuetang.error.message || xuetang.error.code} (Run <code>xt-cli auth login</code> on server)
              </div>
            )}

            {xtTab === 'hw' ? (
              xuetang.homeworks?.length ? (
                xuetang.homeworks.map((hw) => (
                  <div className={`list-item ${hw.done ? 'done' : ''}`} key={hw.id}>
                    {hw.source === 'custom' && (
                      <button className="btn-icon" onClick={() => toggleCustomHw(hw)}>
                        {hw.done ? <CheckCircle2 size={18} color="#22c55e" /> : <Circle size={18} />}
                      </button>
                    )}
                    <div className="item-main">
                      <div className="item-title">{hw.title}</div>
                      <div className="item-meta">
                        <span className="badge">{hw.course}</span>
                        {hw.deadline && <span>Due: {hw.deadline}</span>}
                        {hw.source === 'custom' && <span className="badge green">Custom</span>}
                      </div>
                    </div>
                    <button className="btn-icon" onClick={() => removeHw(hw)} title="Remove / dismiss">
                      <Trash2 size={15} />
                    </button>
                  </div>
                ))
              ) : (
                <div className="empty">No pending homework.</div>
              )
            ) : xuetang.notifications?.length ? (
              xuetang.notifications.map((n, idx) => (
                <div className="list-item" key={n.id || idx}>
                  <div className="item-main">
                    <div className="item-title">{n.title}</div>
                    <div className="item-meta">
                      {n.course && <span className="badge">{n.course}</span>}
                      {n.published_at && <span>{n.published_at}</span>}
                    </div>
                  </div>
                </div>
              ))
            ) : (
              <div className="empty">No unread notifications.</div>
            )}
          </div>
        </section>

        {/* 3. Important Emails */}
        <section className="card">
          <div className="card-header">
            <div className="card-title">
              <Mail size={18} /> Important Email
            </div>
            <div className="tabs">
              <button
                className={`tab ${importantOnly ? 'active' : ''}`}
                onClick={() => setImportantOnly(true)}
              >
                Important
              </button>
              <button
                className={`tab ${!importantOnly ? 'active' : ''}`}
                onClick={() => setImportantOnly(false)}
              >
                All
              </button>
              <button className="btn-icon" onClick={handleSyncEmails} disabled={syncingEmails} title="Sync IMAP">
                <RefreshCw size={15} />
              </button>
            </div>
          </div>
          <div className="card-body">
            {emailSyncErrors.length > 0 && (
              <div className="error-box">
                {emailSyncErrors.map((e, i) => (
                  <div key={i}>{e}</div>
                ))}
              </div>
            )}
            {emails.length ? (
              emails.map((em) => (
                <div className="list-item" key={em.uid_key}>
                  <div className="item-main">
                    <div className="item-title">{em.subject}</div>
                    <div className="item-meta">
                      <span className="badge">{em.category || 'mail'}</span>
                      <span>{em.sender}</span>
                    </div>
                    {em.summary && <div className="item-meta">{em.summary}</div>}
                  </div>
                </div>
              ))
            ) : (
              <div className="empty">
                No emails yet. Click the Settings icon to add an IMAP email address, then tap Sync.
              </div>
            )}
          </div>
        </section>

        {/* 4. Todo List */}
        <section className="card">
          <div className="card-header">
            <div className="card-title">
              <CheckCircle2 size={18} /> Todo List
            </div>
            <span className="badge">{todos.filter((t) => !t.done).length} left</span>
          </div>
          <form className="inline-form" onSubmit={handleAddTodo}>
            <input
              placeholder="Add a todo..."
              value={newTodo}
              onChange={(e) => setNewTodo(e.target.value)}
            />
            <button className="btn btn-primary" type="submit">
              <Plus size={16} />
            </button>
          </form>
          <div className="card-body">
            {todos.length ? (
              todos.map((t) => (
                <div className={`list-item ${t.done ? 'done' : ''}`} key={t.id}>
                  <button className="btn-icon" onClick={() => toggleTodo(t)}>
                    {t.done ? <CheckCircle2 size={18} color="#22c55e" /> : <Circle size={18} />}
                  </button>
                  <div className="item-main">
                    <div className="item-title">{t.title}</div>
                    <div className="item-meta">
                      {t.due_date && <span>Due: {t.due_date}</span>}
                      {t.source === 'voice' && <span className="badge green">Voice</span>}
                    </div>
                  </div>
                  <button className="btn-icon" onClick={() => removeTodo(t.id)}>
                    <Trash2 size={15} />
                  </button>
                </div>
              ))
            ) : (
              <div className="empty">All clear! Add a todo or use Voice Add.</div>
            )}
          </div>
        </section>

        {/* 5. Calendar */}
        <section className="card" style={{ gridColumn: 'span 2' }}>
          <div className="card-header">
            <div className="card-title">
              <CalendarIcon size={18} /> Calendar & Upcoming Events
            </div>
            <button className="btn" onClick={() => setShowEventForm((v) => !v)}>
              <Plus size={15} /> Add Event
            </button>
          </div>

          {showEventForm && (
            <form className="stack-form" onSubmit={handleAddEvent}>
              <input
                placeholder="Event title"
                value={newEvent.title}
                onChange={(e) => setNewEvent({ ...newEvent, title: e.target.value })}
                required
              />
              <div style={{ display: 'flex', gap: 8 }}>
                <input
                  type="datetime-local"
                  value={newEvent.start_time}
                  onChange={(e) => setNewEvent({ ...newEvent, start_time: e.target.value })}
                  required
                />
                <input
                  placeholder="Location (optional)"
                  value={newEvent.location}
                  onChange={(e) => setNewEvent({ ...newEvent, location: e.target.value })}
                />
              </div>
              <button className="btn btn-primary" type="submit">Save Event</button>
            </form>
          )}

          <div className="card-body">
            {events.length ? (
              events.map((ev) => (
                <div className="list-item" key={ev.id}>
                  <div className="item-main">
                    <div className="item-title">{ev.title}</div>
                    <div className="item-meta">
                      <span>{ev.start_time.replace('T', ' ')}</span>
                      {ev.location && <span>@ {ev.location}</span>}
                      {ev.source === 'voice' && <span className="badge green">Voice</span>}
                    </div>
                  </div>
                  <button className="btn-icon" onClick={() => removeEvent(ev.id)}>
                    <Trash2 size={15} />
                  </button>
                </div>
              ))
            ) : (
              <div className="empty">No upcoming events. Tap Add Event or say &ldquo;Meeting tomorrow at 3pm&rdquo;.</div>
            )}
          </div>
        </section>
      </main>

      {/* Voice Modal */}
      {showVoice && (
        <VoiceModal
          onClose={() => setShowVoice(false)}
          onCreated={() => {
            setShowVoice(false);
            loadAll();
          }}
        />
      )}

      {/* AI Session Detail & Voice Reply Modal */}
      {selectedSession && (
        <SessionModal
          session={selectedSession}
          onClose={() => setSelectedSession(null)}
        />
      )}

      {/* Email Settings Modal */}
      {showSettings && (
        <div className="modal-backdrop" onClick={() => setShowSettings(false)}>
          <div className="modal" onClick={(e) => e.stopPropagation()}>
            <div className="modal-header">
              <strong>IMAP Email Accounts</strong>
              <button className="btn-icon" onClick={() => setShowSettings(false)}>
                <X size={18} />
              </button>
            </div>
            <form className="stack-form" onSubmit={handleAddAccount}>
              <input
                placeholder="Label (e.g. Tsinghua / Gmail)"
                value={newAccount.label}
                onChange={(e) => setNewAccount({ ...newAccount, label: e.target.value })}
                required
              />
              <input
                placeholder="Email address"
                value={newAccount.email}
                onChange={(e) => setNewAccount({ ...newAccount, email: e.target.value, username: newAccount.username || e.target.value })}
                required
              />
              <div style={{ display: 'flex', gap: 8 }}>
                <input
                  placeholder="IMAP Host (e.g. mails.tsinghua.edu.cn)"
                  value={newAccount.imap_host}
                  onChange={(e) => setNewAccount({ ...newAccount, imap_host: e.target.value })}
                  required
                />
                <input
                  style={{ width: 90 }}
                  type="number"
                  placeholder="Port"
                  value={newAccount.imap_port}
                  onChange={(e) => setNewAccount({ ...newAccount, imap_port: e.target.value })}
                />
              </div>
              <input
                placeholder="IMAP Username"
                value={newAccount.username}
                onChange={(e) => setNewAccount({ ...newAccount, username: e.target.value })}
                required
              />
              <input
                type="password"
                placeholder="IMAP Password / App Password"
                value={newAccount.password}
                onChange={(e) => setNewAccount({ ...newAccount, password: e.target.value })}
                required
              />
              <div style={{ display: 'flex', gap: 8 }}>
                <button className="btn" type="button" onClick={handleTestNewAccount} disabled={testingAccount}>
                  {testingAccount ? 'Testing...' : 'Test Connection'}
                </button>
                <button className="btn btn-primary" type="submit" style={{ flex: 1 }}>Add Account</button>
              </div>
            </form>

            {accountTestMsg && (
              <div
                className="error-box"
                style={
                  accountTestMsg.ok
                    ? { background: 'rgba(34, 197, 94, 0.16)', color: '#86efac', marginBottom: 10 }
                    : { marginBottom: 10 }
                }
              >
                {accountTestMsg.text}
              </div>
            )}

            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              {accounts.map((a) => (
                <div className="list-item" key={a.id}>
                  <div className="item-main">
                    <div className="item-title">{a.label} ({a.email})</div>
                    <div className="item-meta">{a.imap_host}:{a.imap_port}</div>
                  </div>
                  <button className="btn" style={{ padding: '5px 10px', fontSize: '0.78rem' }} onClick={() => handleTestSavedAccount(a)} disabled={testingAccount}>
                    Test
                  </button>
                  <button className="btn-icon" onClick={() => handleDeleteAccount(a.id)}>
                    <Trash2 size={15} />
                  </button>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function VoiceModal({ onClose, onCreated }) {
  const [lang, setLang] = useState('zh-CN');
  const [listening, setListening] = useState(false);
  const [transcript, setTranscript] = useState('');
  const [status, setStatus] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const recRef = useRef(null);

  const startListening = () => {
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SR) {
      setStatus('Browser Speech API unavailable (requires HTTPS on LAN). You can type below.');
      return;
    }
    const rec = new SR();
    rec.lang = lang;
    rec.interimResults = true;
    rec.onstart = () => {
      setListening(true);
      setStatus('Listening...');
    };
    rec.onresult = (e) => {
      const text = Array.from(e.results)
        .map((r) => r[0].transcript)
        .join('');
      setTranscript(text);
    };
    rec.onerror = (e) => {
      setListening(false);
      setStatus(`Speech error: ${e.error}`);
    };
    rec.onend = () => {
      setListening(false);
    };
    recRef.current = rec;
    rec.start();
  };

  const stopListening = () => {
    recRef.current?.stop();
    setListening(false);
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!transcript.trim()) return;
    setSubmitting(true);
    setStatus('Parsing with AI...');
    try {
      const res = await api.parseVoice(transcript.trim(), true);
      setStatus(`Added ${res.parsed?.intent || 'item'}: ${res.parsed?.title || ''}`);
      setTimeout(onCreated, 600);
    } catch (err) {
      setStatus(`Failed: ${err.message}`);
      setSubmitting(false);
    }
  };

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal" onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <strong>Voice Add (Todo / Calendar / HW)</strong>
          <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
            <select style={{ width: 'auto' }} value={lang} onChange={(e) => setLang(e.target.value)}>
              <option value="zh-CN">中文</option>
              <option value="en-US">English</option>
            </select>
            <button className="btn-icon" onClick={onClose}>
              <X size={18} />
            </button>
          </div>
        </div>

        <div className="voice-box">
          <button
            className={`mic-circle ${listening ? 'listening' : ''}`}
            onClick={listening ? stopListening : startListening}
          >
            {listening ? <MicOff size={30} /> : <Mic size={30} />}
          </button>
          <div className="item-meta">{status || 'Tap the mic and speak (e.g. "明天下午3点开组会")'}</div>
        </div>

        <form className="stack-form" onSubmit={handleSubmit}>
          <input
            placeholder="Transcript (or type manually)..."
            value={transcript}
            onChange={(e) => setTranscript(e.target.value)}
          />
          <button className="btn btn-primary" type="submit" disabled={submitting || !transcript.trim()}>
            {submitting ? 'Adding...' : 'Parse & Add'}
          </button>
        </form>
      </div>
    </div>
  );
}

function SessionModal({ session, onClose }) {
  const [lang, setLang] = useState('zh-CN');
  const [listening, setListening] = useState(false);
  const [replyText, setReplyText] = useState('');
  const [status, setStatus] = useState('');
  const [sending, setSending] = useState(false);
  const [replies, setReplies] = useState([]);
  const recRef = useRef(null);

  useEffect(() => {
    api.getAiReplies(session.id).then((r) => setReplies(r.replies || [])).catch(() => {});
  }, [session.id]);

  const startListening = () => {
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SR) {
      setStatus('Speech API unavailable (needs HTTPS on LAN). Type your reply below.');
      return;
    }
    const rec = new SR();
    rec.lang = lang;
    rec.interimResults = true;
    rec.onstart = () => {
      setListening(true);
      setStatus('Listening...');
    };
    rec.onresult = (e) => {
      const text = Array.from(e.results)
        .map((r) => r[0].transcript)
        .join('');
      setReplyText(text);
    };
    rec.onerror = (e) => {
      setListening(false);
      setStatus(`Speech error: ${e.error}`);
    };
    rec.onend = () => setListening(false);
    recRef.current = rec;
    rec.start();
  };

  const stopListening = () => {
    recRef.current?.stop();
    setListening(false);
  };

  const handleSend = async (e) => {
    e.preventDefault();
    if (!replyText.trim()) return;
    setSending(true);
    try {
      await api.sendAiReply({
        session_id: session.id,
        agent: session.agent,
        text: replyText.trim(),
      });
      setReplyText('');
      setStatus('Reply queued!');
      const r = await api.getAiReplies(session.id);
      setReplies(r.replies || []);
    } catch (err) {
      setStatus(`Failed: ${err.message}`);
    } finally {
      setSending(false);
    }
  };

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal" style={{ maxWidth: 620 }} onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <div>
            <strong>{session.display_name}</strong>
            <div className="item-meta">
              <span className="badge">{session.agent}</span>
              {session.directory && <span>Dir: {session.directory}</span>}
              {session.last_active && <span>{session.last_active}</span>}
            </div>
          </div>
          <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
            <select style={{ width: 'auto' }} value={lang} onChange={(e) => setLang(e.target.value)}>
              <option value="zh-CN">中文</option>
              <option value="en-US">English</option>
            </select>
            <button className="btn-icon" onClick={onClose}>
              <X size={18} />
            </button>
          </div>
        </div>

        <div className="item-meta" style={{ marginBottom: 6 }}>Latest AI Reply:</div>
        <div className="reply-box">{session.full_reply || session.summary || 'No reply yet.'}</div>

        <form className="inline-form" onSubmit={handleSend}>
          <button
            type="button"
            className="btn"
            style={listening ? { background: 'var(--red)', color: '#fff' } : undefined}
            onClick={listening ? stopListening : startListening}
            title="Voice reply"
          >
            {listening ? <MicOff size={16} /> : <Mic size={16} />}
          </button>
          <input
            placeholder="Voice or type a reply..."
            value={replyText}
            onChange={(e) => setReplyText(e.target.value)}
          />
          <button className="btn btn-primary" type="submit" disabled={sending || !replyText.trim()}>
            <Send size={15} />
          </button>
        </form>
        {status && <div className="item-meta" style={{ marginBottom: 8 }}>{status}</div>}

        {replies.length > 0 && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 6, maxHeight: 120, overflowY: 'auto' }}>
            {replies.map((r) => (
              <div className="list-item" key={r.id} style={{ padding: '7px 10px' }}>
                <div className="item-main">
                  <div className="item-title" style={{ fontSize: '0.84rem' }}>{r.text}</div>
                  <div className="item-meta">{r.created_at} · {r.status}</div>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
