import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  Archive,
  BookOpen,
  Calendar as CalendarIcon,
  Check,
  CheckCircle2,
  Circle,
  Cpu,
  ExternalLink,
  Eye,
  EyeOff,
  Folder,
  GraduationCap,
  GripVertical,
  Mail,
  Maximize2,
  Mic,
  MicOff,
  Minimize2,
  Plus,
  RefreshCw,
  RotateCcw,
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

function renderInlineMd(text) {
  const parts = String(text || '').split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  return parts.map((part, i) => {
    if (part.startsWith('**') && part.endsWith('**') && part.length > 4) {
      return <strong key={i}>{part.slice(2, -2)}</strong>;
    }
    if (part.startsWith('`') && part.endsWith('`') && part.length > 2) {
      return (
        <code key={i} style={{ background: 'rgba(255,255,255,0.08)', padding: '1px 5px', borderRadius: 5, fontSize: '0.84em' }}>
          {part.slice(1, -1)}
        </code>
      );
    }
    return <React.Fragment key={i}>{part}</React.Fragment>;
  });
}

function renderMarkdown(text) {
  return String(text || '')
    .split('\n')
    .map((line, idx) => {
      const h = line.match(/^#{1,3}\s+(.*)$/);
      if (h) {
        return <div key={idx} style={{ fontWeight: 700, marginTop: idx ? 8 : 0, marginBottom: 4 }}>{renderInlineMd(h[1])}</div>;
      }
      const b = line.match(/^\s*[-*]\s+(.*)$/);
      if (b) {
        return <div key={idx} style={{ paddingLeft: 12 }}>• {renderInlineMd(b[1])}</div>;
      }
      if (!line.trim()) {
        return <div key={idx} style={{ height: 6 }} />;
      }
      return <div key={idx}>{renderInlineMd(line)}</div>;
    });
}

function parseCourseDate(dateStr) {
  if (!dateStr) return new Date();
  const clean = String(dateStr).replace(/[^0-9]/g, '');
  if (clean.length === 8) {
    return new Date(Number(clean.slice(0, 4)), Number(clean.slice(4, 6)) - 1, Number(clean.slice(6, 8)));
  }
  const parsed = new Date(dateStr);
  return Number.isNaN(parsed.getTime()) ? new Date() : parsed;
}

function courseDayOffset(dateStr) {
  const target = parseCourseDate(dateStr);
  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const tDay = new Date(target.getFullYear(), target.getMonth(), target.getDate());
  return Math.round((tDay - today) / 86400000);
}

function isExamCourse(c) {
  const s = `${c.status || ''} ${c.course || ''}`;
  return /考试|exam|期末|期中/i.test(s);
}

function formatCourseDayDate(dateStr) {
  const d = parseCourseDate(dateStr);
  const day = d.toLocaleDateString('en-US', { weekday: 'short' });
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const dt = String(d.getDate()).padStart(2, '0');
  return `${day} ${m}/${dt}`;
}

function courseStyle(dateStr) {
  const offset = Math.max(0, courseDayOffset(dateStr));
  const p = COURSE_PALETTE[offset % COURSE_PALETTE.length];
  return { '--course-color': p.color, '--course-bg': p.bg };
}

function formatShortTime(isoStr) {
  if (!isoStr) return '';
  const d = new Date(isoStr);
  if (Number.isNaN(d.getTime())) {
    const m = String(isoStr).match(/(\d{2}:\d{2})/);
    return m ? m[1] : String(isoStr).slice(0, 16);
  }
  const now = new Date();
  const sameDay =
    d.getFullYear() === now.getFullYear() &&
    d.getMonth() === now.getMonth() &&
    d.getDate() === now.getDate();
  if (sameDay) {
    return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  }
  return `${d.getMonth() + 1}/${d.getDate()} ${d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}`;
}

function renderLinkedText(text) {
  if (!text) return null;
  const parts = String(text).split(/(https?:\/\/[^\s<>"]+)/g);
  return parts.map((part, i) =>
    /^https?:\/\//.test(part) ? (
      <a key={i} href={part} target="_blank" rel="noreferrer" className="inline-link">
        {part}
      </a>
    ) : (
      <React.Fragment key={i}>{part}</React.Fragment>
    )
  );
}

/**
 * Touch & mouse horizontal swipe wrapper that never fights vertical scroll or left drag handles.
 * Swipe right -> onSwipeRight (e.g. Finish / Mark Read)
 * Swipe left  -> onSwipeLeft  (e.g. Archive / Mark Read)
 */
function SwipeRow({
  children,
  onSwipeRight,
  onSwipeLeft,
  rightLabel = 'Finish',
  leftLabel = 'Archive',
  rightTone = 'green',
  leftTone = 'amber',
  onClick,
  className = '',
  itemRef,
}) {
  const [dx, setDx] = useState(0);
  const [isSwiping, setIsSwiping] = useState(false);
  const startRef = useRef({ active: false, x: 0, y: 0, locked: false, pointerId: null });
  const suppressClickRef = useRef(false);

  const handlePointerDown = (e) => {
    if (e.button != null && e.button !== 0) return;
    if (e.target.closest('.drag-handle, button, a, input, select')) return;
    startRef.current = { active: true, x: e.clientX, y: e.clientY, locked: false, pointerId: e.pointerId };
  };

  const handlePointerMove = (e) => {
    const st = startRef.current;
    if (!st.active) return;
    const diffX = e.clientX - st.x;
    const diffY = e.clientY - st.y;

    if (!st.locked) {
      if (Math.abs(diffX) < 10 && Math.abs(diffY) < 10) return;
      if (Math.abs(diffY) >= Math.abs(diffX) * 0.9) {
        // User is scrolling vertically; release swipe tracking immediately
        st.active = false;
        return;
      }
      st.locked = true;
      setIsSwiping(true);
      try {
        e.currentTarget.setPointerCapture(e.pointerId);
      } catch {
        // ignore
      }
    }

    let clamped = Math.max(-115, Math.min(115, diffX));
    if (clamped > 0 && !onSwipeRight) clamped = 0;
    if (clamped < 0 && !onSwipeLeft) clamped = 0;
    setDx(clamped);
  };

  const endSwipe = (e, cancelled = false) => {
    const st = startRef.current;
    if (!st.active) return;
    const wasLocked = st.locked;
    st.active = false;
    st.locked = false;
    try {
      if (e.currentTarget.hasPointerCapture?.(e.pointerId)) {
        e.currentTarget.releasePointerCapture(e.pointerId);
      }
    } catch {
      // ignore
    }

    const finalDx = cancelled ? 0 : dx;
    setIsSwiping(false);
    setDx(0);

    if (wasLocked) {
      suppressClickRef.current = true;
      setTimeout(() => {
        suppressClickRef.current = false;
      }, 250);
      if (finalDx >= 64 && onSwipeRight) {
        onSwipeRight();
      } else if (finalDx <= -64 && onSwipeLeft) {
        onSwipeLeft();
      }
    }
  };

  const handleClick = (e) => {
    if (suppressClickRef.current) return;
    if (e.target.closest('.drag-handle, button, a')) return;
    onClick?.(e);
  };

  const rightActive = dx > 12 && onSwipeRight;
  const leftActive = dx < -12 && onSwipeLeft;

  return (
    <div className="swipe-shell" ref={itemRef}>
      {(rightActive || leftActive) && (
        <div
          className={`swipe-backdrop ${rightActive ? `right tone-${rightTone}` : `left tone-${leftTone}`} ${
            Math.abs(dx) >= 64 ? 'ready' : ''
          }`}
        >
          {rightActive ? (
            <span className="swipe-hint">
              <Check size={15} /> {rightLabel}
            </span>
          ) : (
            <span className="swipe-hint">
              {leftTone === 'amber' ? <Archive size={15} /> : <Check size={15} />} {leftLabel}
            </span>
          )}
        </div>
      )}
      <div
        className={`swipe-fg ${className} ${isSwiping ? 'swiping' : ''}`}
        style={{ transform: dx ? `translateX(${dx}px)` : undefined }}
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={(e) => endSwipe(e, false)}
        onPointerCancel={(e) => endSwipe(e, true)}
        onClick={handleClick}
      >
        {children}
      </div>
    </div>
  );
}

export default function App() {
  const [now, setNow] = useState(new Date());
  const [aiStatus, setAiStatus] = useState({
    agents: [],
    sessions: [],
    source: 'remote',
    connected: false,
    host: null,
  });
  const [aiTab, setAiTab] = useState('all');

  const [courses, setCourses] = useState({ ok: true, courses: [], error: null });
  const [expandedSkippedDays, setExpandedSkippedDays] = useState({});
  const [xuetang, setXuetang] = useState({ ok: true, homeworks: [], notifications: [], error: null });
  const [xtTab, setXtTab] = useState('hw'); // 'hw' | 'notice' | 'archive'
  const [selectedNotice, setSelectedNotice] = useState(null);
  const [noticeDetailLoading, setNoticeDetailLoading] = useState(false);

  // Homework drag state
  const [draggingHwId, setDraggingHwId] = useState(null);
  const hwListRef = useRef([]);
  const hwDragIdRef = useRef(null);
  const hwDragDirtyRef = useRef(false);
  const xtBodyRef = useRef(null);
  const hwItemRefs = useRef(new Map());

  const [emails, setEmails] = useState([]);
  const [emailFolders, setEmailFolders] = useState({});
  const [importantOnly, setImportantOnly] = useState(true);
  const [syncingEmails, setSyncingEmails] = useState(false);
  const [emailSyncErrors, setEmailSyncErrors] = useState([]);
  const [emailActionBusy, setEmailActionBusy] = useState(null);
  const [accountTestMsg, setAccountTestMsg] = useState(null);
  const [testingAccount, setTestingAccount] = useState(false);

  const handleMarkEmailRead = async (em) => {
    setEmailActionBusy(em.uid_key);
    try {
      const res = await api.markEmailRead(em.uid_key);
      if (!res.ok) {
        setEmailSyncErrors([res.message || 'Failed to mark read']);
      } else {
        setEmails((prev) =>
          prev.map((item) => (item.uid_key === em.uid_key ? { ...item, is_read: 1 } : item))
        );
      }
    } catch (err) {
      setEmailSyncErrors([err.message]);
    } finally {
      setEmailActionBusy(null);
    }
  };

  const handleMoveEmail = async (em, targetFolder) => {
    if (!targetFolder) return;
    setEmailActionBusy(em.uid_key);
    try {
      const res = await api.moveEmailFolder(em.uid_key, targetFolder);
      if (!res.ok) {
        setEmailSyncErrors([res.message || 'Failed to move email']);
      } else {
        setEmails((prev) =>
          prev.map((item) =>
            item.uid_key === em.uid_key ? { ...item, folder: targetFolder, is_read: 1 } : item
          )
        );
      }
    } catch (err) {
      setEmailSyncErrors([err.message]);
    } finally {
      setEmailActionBusy(null);
    }
  };

  // Todos state
  const [todos, setTodos] = useState([]);
  const [todoTab, setTodoTab] = useState('active'); // 'active' | 'archive'
  const [newTodo, setNewTodo] = useState('');
  const [draggingTodoId, setDraggingTodoId] = useState(null);
  const todosRef = useRef([]);
  const dragIdRef = useRef(null);
  const dragDirtyRef = useRef(false);
  const todoBodyRef = useRef(null);
  const todoItemRefs = useRef(new Map());

  const [events, setEvents] = useState([]);
  const [showEventForm, setShowEventForm] = useState(false);
  const [newEvent, setNewEvent] = useState({ title: '', start_time: '', location: '' });

  const [showHwForm, setShowHwForm] = useState(false);
  const [newHw, setNewHw] = useState({ course: '', title: '', deadline: '' });

  const [showVoice, setShowVoice] = useState(false);
  const [selectedEmail, setSelectedEmail] = useState(null);
  const [selectedSession, setSelectedSession] = useState(null);
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [showSettings, setShowSettings] = useState(false);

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
      // Ignore if browser restricts fullscreen
    }
  };
  const [updateInfo, setUpdateInfo] = useState({ branch: '', commit: '', recent_log: [] });
  const [updatingServer, setUpdatingServer] = useState(false);
  const [updateMsg, setUpdateMsg] = useState('');
  const [accounts, setAccounts] = useState([]);
  const accountLabelByEmail = React.useMemo(() => {
    const m = {};
    for (const a of accounts) {
      if (a.email) m[a.email] = a.label || a.email;
    }
    return m;
  }, [accounts]);
  const [newAccount, setNewAccount] = useState({
    label: '',
    email: '',
    imap_host: '',
    imap_port: 993,
    username: '',
    password: '',
  });

  useEffect(() => {
    todosRef.current = todos;
  }, [todos]);

  useEffect(() => {
    hwListRef.current = xuetang.homeworks || [];
  }, [xuetang.homeworks]);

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
    }, 5000);
    const autoRefreshTimer = setInterval(() => {
      loadAll();
    }, 60000);
    // Auto-reload the page whenever the spare PC deploys a new frontend build
    const currentScript = document.querySelector('script[type="module"][src*="/assets/"]')?.getAttribute('src');
    const versionTimer = setInterval(async () => {
      if (!currentScript) return;
      try {
        const res = await fetch('/', { cache: 'no-store' });
        if (!res.ok) return;
        const html = await res.text();
        const m = html.match(/src="(\/assets\/[^"]+\.js)"/);
        if (m && m[1] !== currentScript) {
          window.location.reload();
        }
      } catch {
        // Ignore transient errors while uvicorn is restarting
      }
    }, 15000);
    return () => {
      clearInterval(aiTimer);
      clearInterval(autoRefreshTimer);
      clearInterval(versionTimer);
    };
  }, [loadAll]);

  useEffect(() => {
    api.getEmails(importantOnly).then((r) => setEmails(r.emails || [])).catch(() => {});
    api.getEmailFolders().then((f) => setEmailFolders(f.folders || {})).catch(() => {});
    api.getEmailAccounts().then((r) => setAccounts(r.accounts || [])).catch(() => {});
  }, [importantOnly]);

  const handleSyncEmails = async (nextImportantOnly = importantOnly) => {
    setSyncingEmails(true);
    setEmailSyncErrors([]);
    try {
      const syncRes = await api.syncEmails();
      if (syncRes.errors?.length) {
        setEmailSyncErrors(syncRes.errors);
      }
      const res = await api.getEmails(nextImportantOnly);
      setEmails(res.emails || []);
      api.getEmailFolders().then((f) => setEmailFolders(f.folders || {})).catch(() => {});
    } catch (err) {
      setEmailSyncErrors([err.message]);
    } finally {
      setSyncingEmails(false);
    }
  };

  // --- Todos Actions (optimistic) ---
  const handleAddTodo = async (e) => {
    e.preventDefault();
    if (!newTodo.trim()) return;
    await api.addTodo({ title: newTodo.trim() });
    setNewTodo('');
    const res = await api.getTodos();
    setTodos(res.todos || []);
  };

  const patchTodoOptimistic = async (id, patch) => {
    setTodos((prev) =>
      prev.map((t) =>
        t.id === id
          ? {
              ...t,
              done: patch.done !== undefined ? (patch.done ? 1 : 0) : t.done,
              archived: patch.archived !== undefined ? (patch.archived ? 1 : 0) : t.archived,
              deleted: patch.deleted !== undefined ? (patch.deleted ? 1 : 0) : t.deleted,
            }
          : t
      )
    );
    try {
      await api.updateTodo(id, patch);
    } catch (err) {
      console.error(err);
      const res = await api.getTodos();
      setTodos(res.todos || []);
    }
  };

  const toggleTodoDone = (t) => patchTodoOptimistic(t.id, { done: !t.done, archived: false, deleted: false });
  const archiveTodo = (t) => patchTodoOptimistic(t.id, { archived: true, deleted: false });
  const restoreTodo = (t) => patchTodoOptimistic(t.id, { archived: false, deleted: false });
  const softDeleteTodo = (t) => patchTodoOptimistic(t.id, { deleted: true, archived: false });

  const permanentDeleteTodo = async (id) => {
    setTodos((prev) => prev.filter((t) => t.id !== id));
    await api.deleteTodo(id, true);
  };

  // Touch + mouse drag-and-drop reorder for active todos
  const handleTodoPointerDown = (e, todoId) => {
    e.preventDefault();
    e.stopPropagation();
    e.currentTarget.setPointerCapture(e.pointerId);
    dragIdRef.current = todoId;
    dragDirtyRef.current = false;
    setDraggingTodoId(todoId);
  };

  const handleTodoPointerMove = (e) => {
    const draggedId = dragIdRef.current;
    if (draggedId == null) return;

    const bodyEl = todoBodyRef.current;
    if (bodyEl) {
      const box = bodyEl.getBoundingClientRect();
      const edge = 36;
      if (e.clientY < box.top + edge) bodyEl.scrollTop -= 8;
      else if (e.clientY > box.bottom - edge) bodyEl.scrollTop += 8;
    }

    const current = todosRef.current;
    const active = current.filter((t) => !t.done && !t.archived && !t.deleted);
    const others = current.filter((t) => t.done || t.archived || t.deleted);
    const fromIdx = active.findIndex((t) => t.id === draggedId);
    if (fromIdx === -1) return;

    let toIdx = fromIdx;
    for (let i = 0; i < active.length; i++) {
      if (active[i].id === draggedId) continue;
      const el = todoItemRefs.current.get(active[i].id);
      if (!el) continue;
      const rect = el.getBoundingClientRect();
      const midY = rect.top + rect.height / 2;
      if (fromIdx < i && e.clientY > midY) toIdx = i;
      else if (fromIdx > i && e.clientY < midY) {
        toIdx = i;
        break;
      }
    }

    if (toIdx !== fromIdx) {
      const nextActive = [...active];
      const [moved] = nextActive.splice(fromIdx, 1);
      nextActive.splice(toIdx, 0, moved);
      const nextAll = [...nextActive, ...others];
      todosRef.current = nextAll;
      dragDirtyRef.current = true;
      setTodos(nextAll);
    }
  };

  const finishTodoDrag = async (e) => {
    if (dragIdRef.current == null) return;
    try {
      if (e.currentTarget.hasPointerCapture?.(e.pointerId)) {
        e.currentTarget.releasePointerCapture(e.pointerId);
      }
    } catch {
      // ignore
    }
    const wasDirty = dragDirtyRef.current;
    dragIdRef.current = null;
    dragDirtyRef.current = false;
    setDraggingTodoId(null);

    if (wasDirty) {
      const orderedIds = todosRef.current.map((t) => t.id);
      try {
        const res = await api.reorderTodos(orderedIds);
        if (res.todos) setTodos(res.todos);
      } catch (err) {
        console.error('Failed to persist todo order:', err);
      }
    }
  };

  // --- 网络学堂 Homework Actions (optimistic) ---
  const handleAddHw = async (e) => {
    e.preventDefault();
    if (!newHw.title.trim() || !newHw.course.trim()) return;
    await api.addCustomHomework(newHw);
    setNewHw({ course: '', title: '', deadline: '' });
    setShowHwForm(false);
    const res = await api.getXuetangOverview();
    setXuetang(res);
  };

  const setHwStatusOptimistic = async (hw, nextStatus) => {
    setXuetang((prev) => ({
      ...prev,
      homeworks: (prev.homeworks || []).map((item) =>
        item.id === hw.id
          ? {
              ...item,
              status: nextStatus,
              done: nextStatus === 'done',
              archived: nextStatus === 'archived',
              deleted: nextStatus === 'deleted',
            }
          : item
      ),
    }));
    try {
      await api.setHomeworkState(hw.id, nextStatus);
    } catch (err) {
      console.error('Failed to update homework state:', err);
      const res = await api.getXuetangOverview();
      setXuetang(res);
    }
  };

  const permanentDeleteCustomHw = async (hw) => {
    if (hw.source !== 'custom') return;
    setXuetang((prev) => ({
      ...prev,
      homeworks: (prev.homeworks || []).filter((item) => item.id !== hw.id),
    }));
    await api.deleteCustomHomework(hw.custom_id, true);
  };

  // Touch + mouse drag-and-drop reorder for active 网络学堂 homeworks
  const handleHwPointerDown = (e, hwId) => {
    e.preventDefault();
    e.stopPropagation();
    e.currentTarget.setPointerCapture(e.pointerId);
    hwDragIdRef.current = hwId;
    hwDragDirtyRef.current = false;
    setDraggingHwId(hwId);
  };

  const handleHwPointerMove = (e) => {
    const draggedId = hwDragIdRef.current;
    if (draggedId == null) return;

    const bodyEl = xtBodyRef.current;
    if (bodyEl) {
      const box = bodyEl.getBoundingClientRect();
      const edge = 36;
      if (e.clientY < box.top + edge) bodyEl.scrollTop -= 8;
      else if (e.clientY > box.bottom - edge) bodyEl.scrollTop += 8;
    }

    const current = hwListRef.current;
    const active = current.filter((h) => h.status === 'active');
    const others = current.filter((h) => h.status !== 'active');
    const fromIdx = active.findIndex((h) => h.id === draggedId);
    if (fromIdx === -1) return;

    let toIdx = fromIdx;
    for (let i = 0; i < active.length; i++) {
      if (active[i].id === draggedId) continue;
      const el = hwItemRefs.current.get(active[i].id);
      if (!el) continue;
      const rect = el.getBoundingClientRect();
      const midY = rect.top + rect.height / 2;
      if (fromIdx < i && e.clientY > midY) toIdx = i;
      else if (fromIdx > i && e.clientY < midY) {
        toIdx = i;
        break;
      }
    }

    if (toIdx !== fromIdx) {
      const nextActive = [...active];
      const [moved] = nextActive.splice(fromIdx, 1);
      nextActive.splice(toIdx, 0, moved);
      const nextAll = [...nextActive, ...others];
      hwListRef.current = nextAll;
      hwDragDirtyRef.current = true;
      setXuetang((prev) => ({ ...prev, homeworks: nextAll }));
    }
  };

  const finishHwDrag = async (e) => {
    if (hwDragIdRef.current == null) return;
    try {
      if (e.currentTarget.hasPointerCapture?.(e.pointerId)) {
        e.currentTarget.releasePointerCapture(e.pointerId);
      }
    } catch {
      // ignore
    }
    const wasDirty = hwDragDirtyRef.current;
    hwDragIdRef.current = null;
    hwDragDirtyRef.current = false;
    setDraggingHwId(null);

    if (wasDirty) {
      const orderedIds = hwListRef.current.filter((h) => h.status === 'active').map((h) => h.id);
      try {
        await api.reorderHomeworks(orderedIds);
      } catch (err) {
        console.error('Failed to persist homework order:', err);
      }
    }
  };

  // --- 网络学堂 Notice Actions ---
  const toggleNoticeRead = async (notice, nextRead) => {
    const targetRead = nextRead !== undefined ? nextRead : !notice.read;
    setXuetang((prev) => ({
      ...prev,
      notifications: (prev.notifications || []).map((n) =>
        n.id === notice.id ? { ...n, read: targetRead } : n
      ),
    }));
    if (selectedNotice && selectedNotice.id === notice.id) {
      setSelectedNotice((prev) => (prev ? { ...prev, read: targetRead } : null));
    }
    try {
      await api.setNoticeRead(notice.id, targetRead);
    } catch (err) {
      console.error('Failed to update notice read state:', err);
    }
  };

  const openNoticeModal = async (notice) => {
    setSelectedNotice(notice);
    if (!notice.content && notice.id) {
      setNoticeDetailLoading(true);
      try {
        const res = await api.getNoticeDetail(notice.id, notice.course_id || notice.course);
        if (res.ok && res.notice) {
          setSelectedNotice((prev) =>
            prev && prev.id === notice.id
              ? {
                  ...prev,
                  content: res.notice.content || prev.content || '',
                  publisher: res.notice.publisher || prev.publisher,
                  url: res.notice.url || prev.url,
                  attachment: res.notice.attachment || null,
                }
              : prev
          );
        }
      } catch (err) {
        console.error(err);
      } finally {
        setNoticeDetailLoading(false);
      }
    }
  };

  // Courses skip toggle
  const toggleSkipCourse = async (c) => {
    const nextSkipped = !c.skipped;
    setCourses((prev) => ({
      ...prev,
      courses: (prev.courses || []).map((item) =>
        item.course_key === c.course_key ? { ...item, skipped: nextSkipped } : item
      ),
    }));
    try {
      if (c.skipped) await api.unskipCourse(c.course_key);
      else await api.skipCourse(c.course_key);
    } catch (err) {
      console.error(err);
      const res = await api.getTodayCourses();
      setCourses(res);
    }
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

  // Settings modal
  const openSettings = async () => {
    setShowSettings(true);
    setUpdateMsg('');
    setAccountTestMsg(null);
    const [accRes, updRes] = await Promise.allSettled([
      api.getEmailAccounts(),
      api.getUpdateStatus(),
    ]);
    if (accRes.status === 'fulfilled') setAccounts(accRes.value.accounts || []);
    if (updRes.status === 'fulfilled') setUpdateInfo(updRes.value);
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

  const handleTriggerUpdate = async () => {
    setUpdatingServer(true);
    setUpdateMsg('Fetching from GitHub...');
    try {
      await api.triggerUpdate();
      setUpdateMsg('Update triggered! Checking GitHub and restarting if new commits exist...');
      setTimeout(async () => {
        try {
          const st = await api.getUpdateStatus();
          setUpdateInfo(st);
        } catch {
          // Server may be mid-restart
        } finally {
          setUpdatingServer(false);
        }
      }, 3500);
    } catch (err) {
      setUpdateMsg(`Failed: ${err.message}`);
      setUpdatingServer(false);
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

  // Derived slices: Todos
  const activeTodos = todos.filter((t) => !t.done && !t.archived && !t.deleted);
  const doneTodos = todos.filter((t) => t.done && !t.archived && !t.deleted);
  const archivedTodos = todos.filter((t) => t.archived && !t.deleted);
  const deletedTodos = todos.filter((t) => t.deleted);

  // Derived slices: 网络学堂 Homeworks & Notices
  const allHws = xuetang.homeworks || [];
  const activeHws = allHws.filter((h) => h.status === 'active');
  const doneHws = allHws.filter((h) => h.status === 'done');
  const archivedHws = allHws.filter((h) => h.status === 'archived');
  const deletedHws = allHws.filter((h) => h.status === 'deleted');

  const allNotices = xuetang.notifications || [];
  const unreadNotices = allNotices.filter((n) => !n.read);
  const readNotices = allNotices.filter((n) => n.read);

  // Derived slices: AI Sessions
  const allSessions = aiStatus.sessions || [];
  const agySessions = allSessions.filter((s) => s.agent_id === 'antigravity-cli');
  const codexSessions = allSessions.filter((s) => s.agent_id === 'codex-vscode');
  const visibleSessions =
    aiTab === 'agy' ? agySessions : aiTab === 'codex' ? codexSessions : allSessions;

  const workingCount = allSessions.filter((s) => s.state === 'working').length;
  const waitingCount = allSessions.filter((s) => s.state === 'waiting').length;
  const doneCount = allSessions.filter((s) => s.state === 'done').length;

  const serverOrigin = typeof window !== 'undefined' ? window.location.origin : 'http://<SPARE-PC-IP>:8000';
  const reporterCmd = `curl.exe -s ${serverOrigin}/api/ai-status/reporter.py -o report_ai_status.py; python report_ai_status.py --server ${serverOrigin} --interval 10`;

  return (
    <div className="app">
      {/* Compact Top Bar */}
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

        {/* Compact Main PC AI Summary Pill */}
        <div className="ai-summary-strip" onClick={!aiStatus.connected ? openSettings : undefined}>
          <span
            className={`dot ${
              (aiStatus.connected || (aiStatus.sessions && aiStatus.sessions.length > 0)) ? (workingCount > 0 ? 'working' : waitingCount > 0 ? 'waiting' : 'done') : 'offline'
            }`}
          />
          <strong>{(aiStatus.connected || (aiStatus.sessions && aiStatus.sessions.length > 0)) ? aiStatus.host || 'Main PC' : 'Main PC Offline'}</strong>
          {(aiStatus.connected || (aiStatus.sessions && aiStatus.sessions.length > 0)) ? (
            <span className="ai-summary-counts">
              {workingCount > 0 && <span className="state-chip working">{workingCount} Replying</span>}
              {waitingCount > 0 && <span className="state-chip waiting">{waitingCount} Waiting</span>}
              <span className="state-chip done">{doneCount} Done</span>
            </span>
          ) : (
            <span className="ai-summary-hint">Tap Settings to connect</span>
          )}
        </div>

        <div className="topbar-actions">
          <button className="btn btn-voice" onClick={() => setShowVoice(true)}>
            <Mic size={15} /> Voice
          </button>
          <button className="btn" onClick={toggleFullscreen} title={isFullscreen ? 'Exit fullscreen' : 'Fullscreen'}>
            {isFullscreen ? <Minimize2 size={15} /> : <Maximize2 size={15} />}
          </button>
          <button className="btn" onClick={loadAll} title="Refresh all">
            <RefreshCw size={15} />
          </button>
          <button className="btn" onClick={openSettings} title="Settings & Main PC Reporter">
            <Settings size={15} />
          </button>
        </div>
      </header>

      {/* Main 3x2 Single-Page Dashboard Grid */}
      <main className="grid">
        {/* 1. AI Sessions */}
        <section className="card card-ai">
          <div className="card-header">
            <div className="card-title">
              <Cpu size={17} /> AI Sessions
            </div>
            <div className="tabs">
              <button className={`tab ${aiTab === 'all' ? 'active' : ''}`} onClick={() => setAiTab('all')}>
                All ({allSessions.length})
              </button>
              <button className={`tab ${aiTab === 'agy' ? 'active' : ''}`} onClick={() => setAiTab('agy')}>
                AGY ({agySessions.length})
              </button>
              <button className={`tab ${aiTab === 'codex' ? 'active' : ''}`} onClick={() => setAiTab('codex')}>
                Codex ({codexSessions.length})
              </button>
            </div>
          </div>

          <div className="card-body">
            {!(aiStatus.connected || (aiStatus.sessions && aiStatus.sessions.length > 0)) ? (
              <div className="empty">
                Waiting for Main PC reporter…
                <div style={{ marginTop: 8 }}>
                  <button className="btn" onClick={openSettings}>
                    Setup Main PC Reporter
                  </button>
                </div>
              </div>
            ) : visibleSessions.length ? (
              visibleSessions.map((s) => (
                <div
                  className={`list-item session-item clickable state-${s.state}`}
                  key={s.id}
                  onClick={() => setSelectedSession(s)}
                  title="Tap to view full reply & send voice/text reply"
                >
                  <div className="item-main">
                    <div className="session-top-row">
                      <span className={`agent-tag ${s.agent_id === 'antigravity-cli' ? 'agy' : 'codex'}`}>
                        {s.agent_name}
                      </span>
                      <span className={`state-chip ${s.state}`}>
                        <span className={`dot ${s.state}`} />
                        {s.state === 'working'
                          ? 'Replying'
                          : s.state === 'waiting'
                          ? 'Needs Input'
                          : s.state === 'done'
                          ? 'Done'
                          : s.state_label || s.state}
                      </span>
                      {s.workspace && (
                        <span className="workspace-tag">
                          <Folder size={11} /> {s.workspace}
                        </span>
                      )}
                      <span className="session-time">{formatShortTime(s.updated_at)}</span>
                    </div>
                    <div className="item-title session-title">{s.display_name || s.title}</div>
                    {(s.summary || s.last_message) && (s.summary || s.last_message) !== s.state_label && (
                      <div className="session-msg">{s.summary || s.last_message}</div>
                    )}
                  </div>
                </div>
              ))
            ) : (
              <div className="empty">
                No recent {aiTab === 'all' ? 'AGY / Codex' : aiTab.toUpperCase()} sessions on Main PC.
              </div>
            )}
          </div>
        </section>

        {/* 2. 网络学堂 (HW drag + swipe finish/archive + Deleted bottom + Notices swipe read & click modal) */}
        <section className="card">
          <div className="card-header">
            <div className="card-title">
              <BookOpen size={17} /> 网络学堂
            </div>
            <div className="tabs">
              <button className={`tab ${xtTab === 'hw' ? 'active' : ''}`} onClick={() => setXtTab('hw')}>
                HW ({activeHws.length})
              </button>
              <button className={`tab ${xtTab === 'notice' ? 'active' : ''}`} onClick={() => setXtTab('notice')}>
                Notices ({unreadNotices.length})
              </button>
              <button
                className={`tab ${xtTab === 'archive' ? 'active' : ''}`}
                onClick={() => setXtTab('archive')}
                title="Archived homeworks"
              >
                <Archive size={12} /> {archivedHws.length}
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

          <div className="card-body" ref={xtBodyRef}>
            {!xuetang.ok && xuetang.error && (
              <div className="error-box">
                xt-cli: {xuetang.error.message || xuetang.error.code} (Run <code>xt-cli auth login</code> on server)
              </div>
            )}

            {xtTab === 'hw' && (
              <>
                {activeHws.length ? (
                  activeHws.map((hw, index) => (
                    <SwipeRow
                      key={hw.id}
                      itemRef={(el) => {
                        if (el) hwItemRefs.current.set(hw.id, el);
                        else hwItemRefs.current.delete(hw.id);
                      }}
                      className={`list-item todo-item ${draggingHwId === hw.id ? 'dragging' : ''}`}
                      rightLabel="Finish"
                      leftLabel="Archive"
                      onSwipeRight={() => setHwStatusOptimistic(hw, 'done')}
                      onSwipeLeft={() => setHwStatusOptimistic(hw, 'archived')}
                    >
                      <div
                        className="drag-handle"
                        onPointerDown={(e) => handleHwPointerDown(e, hw.id)}
                        onPointerMove={handleHwPointerMove}
                        onPointerUp={finishHwDrag}
                        onPointerCancel={finishHwDrag}
                        title="Drag to reorder"
                      >
                        <GripVertical size={15} />
                        <span className="todo-rank">{index + 1}</span>
                      </div>
                      <button
                        className="btn-icon"
                        onClick={() => setHwStatusOptimistic(hw, 'done')}
                        title="Finish (or swipe right)"
                      >
                        <Circle size={17} />
                      </button>
                      <div className="item-main">
                        <div className="item-title">{hw.title}</div>
                        <div className="item-meta">
                          <span className="badge">{hw.course}</span>
                          {hw.deadline && <span>{formatShortTime(hw.deadline)}</span>}
                          {hw.time_remaining && (
                            <span className={hw.urgency === 'overdue' ? 'text-overdue' : ''}>
                              {hw.time_remaining}
                            </span>
                          )}
                          {hw.source === 'custom' && <span className="badge green">Custom</span>}
                        </div>
                      </div>
                      <button
                        className="btn-icon"
                        onClick={() => setHwStatusOptimistic(hw, 'deleted')}
                        title="Move to Deleted"
                      >
                        <Trash2 size={14} />
                      </button>
                    </SwipeRow>
                  ))
                ) : (
                  <div className="empty">No active homework. Swipe right = Finish · Swipe left = Archive.</div>
                )}

                {doneHws.length > 0 && (
                  <>
                    <div className="section-divider">Finished ({doneHws.length})</div>
                    {doneHws.map((hw) => (
                      <SwipeRow
                        key={hw.id}
                        className="list-item done"
                        rightLabel="Undo"
                        leftLabel="Archive"
                        rightTone="sky"
                        onSwipeRight={() => setHwStatusOptimistic(hw, 'active')}
                        onSwipeLeft={() => setHwStatusOptimistic(hw, 'archived')}
                      >
                        <button
                          className="btn-icon"
                          onClick={() => setHwStatusOptimistic(hw, 'active')}
                          title="Mark active"
                        >
                          <CheckCircle2 size={17} color="#22c55e" />
                        </button>
                        <div className="item-main">
                          <div className="item-title">{hw.title}</div>
                          <div className="item-meta">
                            <span className="badge">{hw.course}</span>
                            {hw.deadline && <span>{formatShortTime(hw.deadline)}</span>}
                          </div>
                        </div>
                        <button
                          className="btn-icon"
                          onClick={() => setHwStatusOptimistic(hw, 'deleted')}
                          title="Move to Deleted"
                        >
                          <Trash2 size={14} />
                        </button>
                      </SwipeRow>
                    ))}
                  </>
                )}

                {deletedHws.length > 0 && (
                  <>
                    <div className="section-divider">Deleted ({deletedHws.length})</div>
                    {deletedHws.map((hw) => (
                      <div className="list-item deleted-item" key={hw.id}>
                        <div className="item-main">
                          <div className="item-title">{hw.title}</div>
                          <div className="item-meta">
                            <span className="badge">{hw.course}</span>
                          </div>
                        </div>
                        <button
                          className="btn-icon"
                          onClick={() => setHwStatusOptimistic(hw, 'active')}
                          title="Restore to Active"
                        >
                          <RotateCcw size={14} />
                        </button>
                        {hw.source === 'custom' && (
                          <button
                            className="btn-icon"
                            onClick={() => permanentDeleteCustomHw(hw)}
                            title="Delete permanently"
                          >
                            <X size={14} />
                          </button>
                        )}
                      </div>
                    ))}
                  </>
                )}
              </>
            )}

            {xtTab === 'notice' && (
              <>
                {unreadNotices.length ? (
                  unreadNotices.map((n, idx) => (
                    <SwipeRow
                      key={n.id || idx}
                      className="list-item notice-item unread"
                      rightLabel="Read"
                      leftLabel="Read"
                      rightTone="sky"
                      leftTone="sky"
                      onSwipeRight={() => toggleNoticeRead(n, true)}
                      onSwipeLeft={() => toggleNoticeRead(n, true)}
                      onClick={() => openNoticeModal(n)}
                    >
                      <div className="item-main">
                        <div className="item-title">
                          {n.marked_important && <span className="badge warn" style={{ marginRight: 6 }}>!</span>}
                          {n.title}
                        </div>
                        <div className="item-meta">
                          {n.course && <span className="badge">{n.course}</span>}
                          {n.publisher && <span>{n.publisher}</span>}
                          {n.published_at && <span>{formatShortTime(n.published_at)}</span>}
                        </div>
                        {n.content && <div className="notice-snippet">{n.content}</div>}
                      </div>
                      <button
                        className="btn-icon"
                        onClick={(e) => {
                          e.stopPropagation();
                          toggleNoticeRead(n, true);
                        }}
                        title="Mark read (or swipe)"
                      >
                        <Check size={15} />
                      </button>
                    </SwipeRow>
                  ))
                ) : (
                  <div className="empty">All notices read! Tap any notice below to view content.</div>
                )}

                {readNotices.length > 0 && (
                  <>
                    <div className="section-divider">Read ({readNotices.length})</div>
                    {readNotices.map((n, idx) => (
                      <SwipeRow
                        key={n.id || idx}
                        className="list-item notice-item done"
                        rightLabel="Unread"
                        leftLabel="Unread"
                        rightTone="amber"
                        leftTone="amber"
                        onSwipeRight={() => toggleNoticeRead(n, false)}
                        onSwipeLeft={() => toggleNoticeRead(n, false)}
                        onClick={() => openNoticeModal(n)}
                      >
                        <div className="item-main">
                          <div className="item-title">{n.title}</div>
                          <div className="item-meta">
                            {n.course && <span className="badge">{n.course}</span>}
                            {n.published_at && <span>{formatShortTime(n.published_at)}</span>}
                          </div>
                        </div>
                        <button
                          className="btn-icon"
                          onClick={(e) => {
                            e.stopPropagation();
                            toggleNoticeRead(n, false);
                          }}
                          title="Mark unread"
                        >
                          <RotateCcw size={14} />
                        </button>
                      </SwipeRow>
                    ))}
                  </>
                )}
              </>
            )}

            {xtTab === 'archive' && (
              archivedHws.length ? (
                archivedHws.map((hw) => (
                  <div className="list-item" key={hw.id}>
                    <div className="item-main">
                      <div className="item-title">{hw.title}</div>
                      <div className="item-meta">
                        <span className="badge">{hw.course}</span>
                        {hw.deadline && <span>{formatShortTime(hw.deadline)}</span>}
                      </div>
                    </div>
                    <button
                      className="btn-icon"
                      onClick={() => setHwStatusOptimistic(hw, 'active')}
                      title="Restore to Active"
                    >
                      <RotateCcw size={15} />
                    </button>
                    <button
                      className="btn-icon"
                      onClick={() => setHwStatusOptimistic(hw, 'deleted')}
                      title="Move to Deleted"
                    >
                      <Trash2 size={14} />
                    </button>
                  </div>
                ))
              ) : (
                <div className="empty">No archived homework. Swipe left on any homework to archive it.</div>
              )
            )}
          </div>
        </section>

        {/* 3. Important Emails */}
        <section className="card">
          <div className="card-header">
            <div className="card-title">
              <Mail size={17} /> Important Email
            </div>
            <div className="tabs">
              <button
                className={`tab ${importantOnly ? 'active' : ''}`}
                onClick={() => {
                  setImportantOnly(true);
                  handleSyncEmails(true);
                }}
              >
                Important
              </button>
              <button
                className={`tab ${!importantOnly ? 'active' : ''}`}
                onClick={() => {
                  setImportantOnly(false);
                  handleSyncEmails(false);
                }}
              >
                All
              </button>
              <button
                className="btn"
                style={{ padding: '4px 9px', fontSize: '0.75rem' }}
                onClick={() => handleSyncEmails(importantOnly)}
                disabled={syncingEmails}
                title="Sync IMAP"
              >
                <RefreshCw size={13} />
                {syncingEmails ? 'Syncing...' : 'Sync'}
              </button>
            </div>
          </div>
          <div className="card-body">
            {emailSyncErrors.length > 0 && (
              <div className="error-box">
                {emailSyncErrors.map((err, i) => (
                  <div key={i}>{err}</div>
                ))}
              </div>
            )}
            {emails.length ? (
              emails.map((em) => (
                <div
                  className={`list-item ${em.is_read ? 'done' : ''}`}
                  key={em.uid_key}
                  style={{ cursor: 'pointer' }}
                  onClick={() => {
                    setSelectedEmail(em);
                    if (!em.is_read) handleMarkEmailRead(em);
                  }}
                >
                  <div className="item-main">
                    <div className="item-title" style={{ textDecoration: 'none' }}>{em.subject}</div>
                    <div className="item-meta">
                      {em.account_email && (
                        <span className="badge green">
                          {accountLabelByEmail[em.account_email] || em.account_email}
                        </span>
                      )}
                      <span className="badge">{em.folder || 'INBOX'}</span>
                      <span className="badge warn">{em.category || 'mail'}</span>
                      <span>{em.sender}</span>
                    </div>
                    {em.summary && <div className="item-meta">{em.summary}</div>}
                    <div
                      className="item-meta"
                      style={{ marginTop: 6, alignItems: 'center' }}
                      onClick={(e) => e.stopPropagation()}
                    >
                      {!em.is_read && (
                        <button
                          className="btn"
                          style={{ padding: '4px 9px', fontSize: '0.75rem' }}
                          disabled={emailActionBusy === em.uid_key}
                          onClick={() => handleMarkEmailRead(em)}
                        >
                          Mark Read
                        </button>
                      )}
                      {em.recommended_folder &&
                        (emailFolders[em.account_email] || []).includes(em.recommended_folder) &&
                        em.recommended_folder !== (em.folder || 'INBOX') && (
                        <button
                          className="btn btn-primary"
                          style={{ padding: '4px 9px', fontSize: '0.75rem' }}
                          disabled={emailActionBusy === em.uid_key}
                          onClick={() => handleMoveEmail(em, em.recommended_folder)}
                        >
                          Move → {em.recommended_folder}
                        </button>
                      )}
                      <select
                        style={{ width: 'auto', padding: '3px 7px', fontSize: '0.75rem' }}
                        value=""
                        disabled={emailActionBusy === em.uid_key}
                        onChange={(e) => {
                          if (e.target.value) handleMoveEmail(em, e.target.value);
                        }}
                      >
                        <option value="">Move to...</option>
                        {(emailFolders[em.account_email] || [])
                          .filter((f) => f !== (em.folder || 'INBOX'))
                          .map((f) => (
                            <option key={f} value={f}>{f}</option>
                          ))}
                      </select>
                    </div>
                  </div>
                </div>
              ))
            ) : (
              <div className="empty">
                No emails yet. Click Settings to add an IMAP account, then tap Sync.
              </div>
            )}
          </div>
        </section>

        {/* 4. Todo List (ascending + drag + swipe right finish + swipe left archive + Deleted on bottom) */}
        <section className="card">
          <div className="card-header">
            <div className="card-title">
              <CheckCircle2 size={17} /> Todo List
            </div>
            <div className="tabs">
              <button
                className={`tab ${todoTab === 'active' ? 'active' : ''}`}
                onClick={() => setTodoTab('active')}
              >
                Active ({activeTodos.length})
              </button>
              <button
                className={`tab ${todoTab === 'archive' ? 'active' : ''}`}
                onClick={() => setTodoTab('archive')}
                title="Archived todos"
              >
                <Archive size={12} /> {archivedTodos.length}
              </button>
            </div>
          </div>

          {todoTab === 'active' && (
            <form className="inline-form" onSubmit={handleAddTodo}>
              <input
                placeholder="Add a todo..."
                value={newTodo}
                onChange={(e) => setNewTodo(e.target.value)}
              />
              <button
                className="btn"
                type="button"
                onClick={() => setShowVoice(true)}
                title="Voice add todo"
              >
                <Mic size={16} />
              </button>
              <button className="btn btn-primary" type="submit">
                <Plus size={16} />
              </button>
            </form>
          )}

          <div className="card-body" ref={todoBodyRef}>
            {todoTab === 'active' ? (
              <>
                {activeTodos.length ? (
                  activeTodos.map((t, index) => (
                    <SwipeRow
                      key={t.id}
                      itemRef={(el) => {
                        if (el) todoItemRefs.current.set(t.id, el);
                        else todoItemRefs.current.delete(t.id);
                      }}
                      className={`list-item todo-item ${draggingTodoId === t.id ? 'dragging' : ''}`}
                      rightLabel="Finish"
                      leftLabel="Archive"
                      onSwipeRight={() => toggleTodoDone(t)}
                      onSwipeLeft={() => archiveTodo(t)}
                    >
                      <div
                        className="drag-handle"
                        onPointerDown={(e) => handleTodoPointerDown(e, t.id)}
                        onPointerMove={handleTodoPointerMove}
                        onPointerUp={finishTodoDrag}
                        onPointerCancel={finishTodoDrag}
                        title="Drag to reorder"
                      >
                        <GripVertical size={15} />
                        <span className="todo-rank">{index + 1}</span>
                      </div>
                      <button className="btn-icon" onClick={() => toggleTodoDone(t)} title="Finish (or swipe right)">
                        <Circle size={17} />
                      </button>
                      <div className="item-main">
                        <div className="item-title">{t.title}</div>
                        {(t.due_date || t.source === 'voice') && (
                          <div className="item-meta">
                            {t.due_date && <span>Due: {t.due_date}</span>}
                            {t.source === 'voice' && <span className="badge green">Voice</span>}
                          </div>
                        )}
                      </div>
                      <button className="btn-icon" onClick={() => softDeleteTodo(t)} title="Move to Deleted">
                        <Trash2 size={14} />
                      </button>
                    </SwipeRow>
                  ))
                ) : (
                  <div className="empty">All clear! Swipe right = Finish · Swipe left = Archive.</div>
                )}

                {doneTodos.length > 0 && (
                  <>
                    <div className="section-divider">Finished ({doneTodos.length})</div>
                    {doneTodos.map((t) => (
                      <SwipeRow
                        key={t.id}
                        className="list-item done"
                        rightLabel="Undo"
                        leftLabel="Archive"
                        rightTone="sky"
                        onSwipeRight={() => toggleTodoDone(t)}
                        onSwipeLeft={() => archiveTodo(t)}
                      >
                        <button className="btn-icon" onClick={() => toggleTodoDone(t)} title="Undo">
                          <CheckCircle2 size={17} color="#22c55e" />
                        </button>
                        <div className="item-main">
                          <div className="item-title">{t.title}</div>
                          {t.due_date && (
                            <div className="item-meta">
                              <span>Due: {t.due_date}</span>
                            </div>
                          )}
                        </div>
                        <button className="btn-icon" onClick={() => softDeleteTodo(t)} title="Move to Deleted">
                          <Trash2 size={14} />
                        </button>
                      </SwipeRow>
                    ))}
                  </>
                )}

                {deletedTodos.length > 0 && (
                  <>
                    <div className="section-divider">Deleted ({deletedTodos.length})</div>
                    {deletedTodos.map((t) => (
                      <div className="list-item deleted-item" key={t.id}>
                        <div className="item-main">
                          <div className="item-title">{t.title}</div>
                        </div>
                        <button className="btn-icon" onClick={() => restoreTodo(t)} title="Restore">
                          <RotateCcw size={14} />
                        </button>
                        <button
                          className="btn-icon"
                          onClick={() => permanentDeleteTodo(t.id)}
                          title="Delete permanently"
                        >
                          <X size={14} />
                        </button>
                      </div>
                    ))}
                  </>
                )}
              </>
            ) : archivedTodos.length ? (
              archivedTodos.map((t) => (
                <div className="list-item" key={t.id}>
                  <div className="item-main">
                    <div className="item-title">{t.title}</div>
                    {t.due_date && (
                      <div className="item-meta">
                        <span>Due: {t.due_date}</span>
                      </div>
                    )}
                  </div>
                  <button className="btn-icon" onClick={() => restoreTodo(t)} title="Restore">
                    <RotateCcw size={15} />
                  </button>
                  <button className="btn-icon" onClick={() => softDeleteTodo(t)} title="Move to Deleted">
                    <Trash2 size={14} />
                  </button>
                </div>
              ))
            ) : (
              <div className="empty">No archived todos. Swipe left on any todo to archive it.</div>
            )}
          </div>
        </section>

        {/* 5. Today's Courses */}
        <section className="card">
          <div className="card-header">
            <div className="card-title">
              <GraduationCap size={17} /> Today&apos;s Courses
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
              (() => {
                // Filter: keep all exams, but only keep normal classes (上课) within 7 days
                const visible = courses.courses.filter((c) => isExamCourse(c) || courseDayOffset(c.date) <= 6);
                const groups = [];
                const map = new Map();
                for (const c of visible) {
                  const dk = c.date || 'today';
                  if (!map.has(dk)) {
                    const g = { date: dk, going: [], skipped: [] };
                    map.set(dk, g);
                    groups.push(g);
                  }
                  if (c.skipped) map.get(dk).skipped.push(c);
                  else map.get(dk).going.push(c);
                }
                if (!groups.length) {
                  return <div className="empty">No courses scheduled.</div>;
                }
                return groups.map((g) => {
                  const dayStyle = courseStyle(g.date);
                  const isOpen = Boolean(expandedSkippedDays[g.date]);
                  return (
                    <div key={g.date} style={{ ...dayStyle, display: 'flex', flexDirection: 'column', marginTop: 4 }}>
                      {/* Folder Tab sticking out top-left */}
                      <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                        <div
                          style={{
                            display: 'inline-flex',
                            alignItems: 'center',
                            gap: 6,
                            padding: '4px 12px',
                            background: 'var(--course-bg)',
                            border: '1px solid var(--course-color)',
                            borderBottom: 'none',
                            borderRadius: '10px 10px 0 0',
                            fontSize: '0.78rem',
                            fontWeight: 700,
                            color: 'var(--course-color)',
                          }}
                        >
                          <span>{formatCourseDayDate(g.date)}</span>
                          {g.skipped.length > 0 && (
                            <button
                              className="btn-icon"
                              style={{ width: 'auto', height: 18, padding: '0 4px', fontSize: '0.74rem', gap: 2, color: 'var(--course-color)' }}
                              onClick={() =>
                                setExpandedSkippedDays((prev) => ({ ...prev, [g.date]: !prev[g.date] }))
                              }
                              title="Show/hide skipped classes"
                            >
                              <span>{isOpen ? '▴' : '▾'}</span>
                              <span>{g.skipped.length}</span>
                            </button>
                          )}
                        </div>
                      </div>

                      {/* Folder Body */}
                      <div
                        style={{
                          border: '1px solid var(--course-color)',
                          background: 'var(--course-bg)',
                          borderRadius: '0 14px 14px 14px',
                          padding: '8px 10px',
                          display: 'flex',
                          flexDirection: 'column',
                          gap: 6,
                        }}
                      >

                      {g.going.map((c, idx) => {
                        const exam = isExamCourse(c);
                        return (
                          <div
                            className="course-item"
                            style={{
                              borderLeftColor: exam ? '#ef4444' : 'var(--course-color)',
                              background: exam ? 'rgba(239, 68, 68, 0.14)' : 'rgba(15, 23, 42, 0.45)',
                              padding: '8px 10px',
                            }}
                            key={c.course_key || idx}
                          >
                            <div className="course-time" style={exam ? { color: '#fca5a5' } : undefined}>
                              {c.start_time}
                              {c.end_time ? ` - ${c.end_time}` : ''}
                            </div>
                            <div className="item-main">
                              <div className="item-title">{c.course}</div>
                              <div className="item-meta">
                                {c.room && <span>@ {c.room}</span>}
                                {exam ? (
                                  <span className="badge" style={{ background: 'rgba(239,68,68,0.25)', color: '#fca5a5' }}>
                                    {c.status || '考试'}
                                  </span>
                                ) : (
                                  c.status && <span className="badge">{c.status}</span>
                                )}
                              </div>
                            </div>
                            <button
                              className="btn-icon"
                              onClick={() => toggleSkipCourse(c)}
                              title="Hide class"
                            >
                              <EyeOff size={15} />
                            </button>
                          </div>
                        );
                      })}

                      {isOpen &&
                        g.skipped.map((c, idx) => (
                          <div
                            className="course-item skipped"
                            style={{ padding: '7px 10px' }}
                            key={c.course_key || `skip-${idx}`}
                          >
                            <div className="course-time">
                              {c.start_time}
                              {c.end_time ? ` - ${c.end_time}` : ''}
                            </div>
                            <div className="item-main">
                              <div className="item-title">{c.course}</div>
                              <div className="item-meta">{c.room && <span>@ {c.room}</span>}</div>
                            </div>
                            <button
                              className="btn-icon"
                              onClick={() => toggleSkipCourse(c)}
                              title="Restore class"
                            >
                              <Eye size={15} />
                            </button>
                          </div>
                        ))}
                      </div>
                    </div>
                  );
                });
              })()
            ) : (
              <div className="empty">No courses scheduled for today.</div>
            )}
          </div>
        </section>

        {/* 6. Calendar */}
        <section className="card">
          <div className="card-header">
            <div className="card-title">
              <CalendarIcon size={17} /> Calendar
            </div>
            <button className="btn" onClick={() => setShowEventForm((v) => !v)}>
              <Plus size={14} /> Add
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
                  placeholder="Location"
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
                    <Trash2 size={14} />
                  </button>
                </div>
              ))
            ) : (
              <div className="empty">No upcoming events. Tap Add or use Voice Add.</div>
            )}
          </div>
        </section>
      </main>

      {/* Notice Content Modal */}
      {selectedNotice && (
        <div className="modal-backdrop" onClick={() => setSelectedNotice(null)}>
          <div className="modal notice-modal" onClick={(e) => e.stopPropagation()}>
            <div className="modal-header">
              <div style={{ minWidth: 0 }}>
                <div className="notice-modal-title">{selectedNotice.title}</div>
                <div className="item-meta" style={{ marginTop: 4 }}>
                  {selectedNotice.course && <span className="badge">{selectedNotice.course}</span>}
                  {selectedNotice.marked_important && <span className="badge warn">Important</span>}
                  {selectedNotice.publisher && <span>{selectedNotice.publisher}</span>}
                  {selectedNotice.published_at && <span>{formatShortTime(selectedNotice.published_at)}</span>}
                </div>
              </div>
              <button className="btn-icon" onClick={() => setSelectedNotice(null)}>
                <X size={18} />
              </button>
            </div>

            <div className="notice-content-body">
              {noticeDetailLoading ? (
                <div className="empty">Loading announcement content...</div>
              ) : selectedNotice.content ? (
                renderLinkedText(selectedNotice.content)
              ) : (
                <div className="empty">No text content in this announcement.</div>
              )}
            </div>

            <div className="notice-modal-footer">
              {selectedNotice.url && (
                <a className="btn" href={selectedNotice.url} target="_blank" rel="noreferrer">
                  <ExternalLink size={14} /> Open on 网络学堂
                </a>
              )}
              <button
                className="btn btn-primary"
                onClick={() => {
                  toggleNoticeRead(selectedNotice, !selectedNotice.read);
                  if (!selectedNotice.read) setSelectedNotice(null);
                }}
              >
                <Check size={14} /> {selectedNotice.read ? 'Mark as Unread' : 'Mark as Read'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* AI Session Detail & Reply Modal */}
      {selectedSession && (
        <SessionModal session={selectedSession} onClose={() => setSelectedSession(null)} />
      )}

      {selectedEmail && (
        <div className="modal-backdrop" onClick={() => setSelectedEmail(null)}>
          <div className="modal" style={{ maxWidth: 620 }} onClick={(e) => e.stopPropagation()}>
            <div className="modal-header">
              <div>
                <strong>{selectedEmail.subject}</strong>
                <div className="item-meta">
                  <span className="badge">{selectedEmail.folder || 'INBOX'}</span>
                  <span className="badge warn">{selectedEmail.category || 'mail'}</span>
                  <span>{selectedEmail.sender}</span>
                  {selectedEmail.date && <span>{selectedEmail.date}</span>}
                </div>
              </div>
              <button className="btn-icon" onClick={() => setSelectedEmail(null)}>
                <X size={18} />
              </button>
            </div>
            {selectedEmail.summary && (
              <div className="item-meta" style={{ marginBottom: 8 }}>
                <strong>AI Summary:</strong> {selectedEmail.summary}
              </div>
            )}
            <div className="reply-box">{selectedEmail.snippet || 'No message body cached.'}</div>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center' }}>
              {selectedEmail.recommended_folder &&
                (emailFolders[selectedEmail.account_email] || []).includes(selectedEmail.recommended_folder) && (
                <button
                  className="btn btn-primary"
                  disabled={emailActionBusy === selectedEmail.uid_key}
                  onClick={async () => {
                    await handleMoveEmail(selectedEmail, selectedEmail.recommended_folder);
                    setSelectedEmail((prev) => prev ? { ...prev, folder: selectedEmail.recommended_folder, is_read: 1 } : null);
                  }}
                >
                  Move → {selectedEmail.recommended_folder}
                </button>
              )}
              <select
                style={{ width: 'auto' }}
                value=""
                disabled={emailActionBusy === selectedEmail.uid_key}
                onChange={async (e) => {
                  const target = e.target.value;
                  if (!target) return;
                  await handleMoveEmail(selectedEmail, target);
                  setSelectedEmail((prev) => prev ? { ...prev, folder: target, is_read: 1 } : null);
                }}
              >
                <option value="">Move to folder...</option>
                {(emailFolders[selectedEmail.account_email] || [])
                  .filter((f) => f !== (selectedEmail.folder || 'INBOX'))
                  .map((f) => (
                    <option key={f} value={f}>{f}</option>
                  ))}
              </select>
            </div>
          </div>
        </div>
      )}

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

      {/* Settings Modal */}
      {showSettings && (
        <div className="modal-backdrop" onClick={() => setShowSettings(false)}>
          <div className="modal" onClick={(e) => e.stopPropagation()}>
            <div className="modal-header">
              <strong>Settings</strong>
              <button className="btn-icon" onClick={() => setShowSettings(false)}>
                <X size={18} />
              </button>
            </div>

            <div className="settings-section">
              <div className="settings-title">
                <span>Main PC AI Sessions Reporter</span>
                <span className={`badge ${aiStatus.connected ? 'green' : 'warn'}`}>
                  {aiStatus.connected ? `Connected: ${aiStatus.host || 'Main PC'}` : 'Waiting for Main PC'}
                </span>
              </div>
              <div className="item-meta" style={{ marginBottom: 8 }}>
                Run this one-liner on your <strong>Main PC</strong> (PowerShell) to stream all live Antigravity CLI &amp; Codex sessions + reply status:
              </div>
              <pre className="code-box">{reporterCmd}</pre>
            </div>

            <div className="settings-section">
              <div className="settings-title">
                <span>GitHub Sync &amp; Immediate Update</span>
                <span className="badge">
                  {updateInfo.branch || 'main'} @ {updateInfo.commit || '—'}
                </span>
              </div>
              <div className="item-meta" style={{ marginBottom: 8 }}>
                Trigger an immediate pull &amp; restart right after <code>git push</code> from your Main PC:
              </div>
              <pre className="code-box" style={{ marginBottom: 8 }}>
                {`git push origin main; curl.exe -s --noproxy "*" -X POST ${serverOrigin}/api/system/update`}
              </pre>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <button className="btn btn-primary" onClick={handleTriggerUpdate} disabled={updatingServer}>
                  <RefreshCw size={14} /> {updatingServer ? 'Updating...' : 'Pull & Update Now'}
                </button>
                {updateMsg && <span className="item-meta">{updateMsg}</span>}
              </div>
            </div>

            <div className="settings-section">
              <div className="settings-title">
                <span>IMAP Email Accounts</span>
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
                    placeholder="IMAP Host"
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
                  <button className="btn btn-primary" type="submit" style={{ flex: 1 }}>
                    Add Account
                  </button>
                  <button
                    className="btn"
                    type="button"
                    onClick={handleTestNewAccount}
                    disabled={testingAccount}
                  >
                    {testingAccount ? 'Testing...' : 'Test Connection'}
                  </button>
                </div>
              </form>

              {accountTestMsg && (
                <div
                  className={accountTestMsg.ok ? 'badge green' : 'error-box'}
                  style={{ display: 'block', marginBottom: 10, padding: '8px 10px', borderRadius: 9 }}
                >
                  {accountTestMsg.text}
                </div>
              )}

              <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                {accounts.map((a) => (
                  <div className="list-item" key={a.id}>
                    <div className="item-main">
                      <div className="item-title">{a.label}</div>
                      <div className="item-meta">{a.imap_host}:{a.imap_port}</div>
                    </div>
                    <button
                      className="btn"
                      style={{ padding: '4px 9px', fontSize: '0.76rem' }}
                      onClick={() => handleTestSavedAccount(a)}
                      disabled={testingAccount}
                    >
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
        agent: session.agent || session.agent_name || 'AI',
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
            <strong>{session.display_name || session.title}</strong>
            <div className="item-meta">
              <span className="badge">{session.agent || session.agent_name}</span>
              {(session.directory || session.workspace) && (
                <span>Dir: {session.directory || session.workspace}</span>
              )}
              {(session.last_active || session.updated_at) && (
                <span>{formatShortTime(session.last_active || session.updated_at)}</span>
              )}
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
        <div className="reply-box">{renderMarkdown(session.full_reply || session.summary || session.last_message || 'No reply yet.')}</div>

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
