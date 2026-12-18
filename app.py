"""
个人周报助手 —— Gradio 主界面
"""

import json, logging, warnings
import html as html_lib
from datetime import date, datetime, timedelta
from pathlib import Path

# 静默 Gradio/Starlette 框架弃用警告
# Gradio 内部 warn() 使用 stacklevel=2，警告归属到 app.py 自身，module 过滤无效，需用 message 匹配
from starlette.exceptions import StarletteDeprecationWarning
warnings.filterwarnings("ignore", category=StarletteDeprecationWarning)
warnings.filterwarnings("ignore", message=r".*(will be removed in Gradio|422_UNPROCESSABLE).*")

import gradio as gr
from sqlalchemy.orm import joinedload

from core.models import (
    init_db, get_session, Project, Task, NextWeekPlan, Setting,
    GOAL_NOT_STARTED, GOAL_IN_PROGRESS, GOAL_COMPLETED,
)
from services.project import (
    list_projects, create_project, update_project, delete_project, update_project_status,
)
from services.task import (
    create_task, update_task, complete_task, undo_complete_task,
    delete_task, get_task, get_tasks_by_week, get_completed_tasks_by_week,
    get_week_total_hours, get_week_completed_hours, get_tasks_grouped_by_project, get_all_tasks, validate_hours,
    reorder_tasks,
)
from services.plan import (
    create_plan, update_plan, delete_plan,
    get_plans_by_target_week, get_plans_grouped_by_project,
    sync_plans_to_tasks, count_unsynced_plans_for_week, get_default_next_week,
)
from services.goal import (
    create_goal, update_goal, get_goal, delete_goal,
    start_goal, complete_goal, undo_complete_goal,
    get_goals_grouped_by_project, count_goals_by_status,
)
from services.report import generate_weekly_report, generate_weekly_plan

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[logging.FileHandler("data/app.log", encoding="utf-8"), logging.StreamHandler()],
)
logger = logging.getLogger("app")
init_db()


def _s(): return get_session()
def _default_week():
    today = date.today()
    monday = today - timedelta(days=today.weekday())
    return monday, monday + timedelta(days=4)
def _parse(s):
    if not s: return None
    try: return datetime.strptime(s.strip(), "%Y-%m-%d").date()
    except ValueError: return None
def _fmt(d): return d.strftime("%Y-%m-%d")
def _proj_choices(active_only=False):
    s = _s()
    try: return [p.name for p in list_projects(s, active_only=active_only)]
    finally: s.close()
def _active_proj_choices(): return _proj_choices(active_only=True)
def _proj_id(name):
    from services.project import get_project_by_name
    s = _s()
    try:
        p = get_project_by_name(s, name)
        return p.id if p else None
    finally: s.close()
def _default_total_hours():
    s = _s()
    try:
        r = s.query(Setting).filter(Setting.key == "total_hours_per_week").first()
        return float(r.value) if r else 40.0
    finally: s.close()


def _make_report_msg_html(success: bool, count: int, is_plan: bool = False) -> str:
    """生成周报状态消息 HTML"""
    if not success:
        return ""
    label = f"计划已生成（{count} 条）" if is_plan else f"周报已生成（{count} 个任务）"
    return f'<span style="color:#2e7d32">✅ {label}</span>'




# ═══════════════════════════ CSS & JS ═══════════════════════════
TREE_CSS = """<style>
.tree { font-family: 'Times New Roman', Times, 'Songti SC', 'Noto Serif SC', serif; font-size: 14px; }
.tree details { margin: 2px 0; }
.tree details > summary { list-style: none; cursor: pointer; padding: 6px 8px; border-radius: 4px; user-select: none; display: flex; align-items: center; gap: 4px; }
.tree details > summary:hover { background: #f0f0f0; }
.tree details > summary::-webkit-details-marker { display: none; }
.tree .proj-summary { font-weight: 600; background: #f8f8f8; }
.tree .proj-summary:hover { background: #ececec; }
.tree .task-row { display: flex; align-items: center; padding: 4px 8px; margin: 1px 0; border-radius: 4px; gap: 6px; }
.tree .task-row:hover { background: #f5f5f5; }
.tree .task-row.done .task-name { text-decoration: line-through; color: #999; }
.tree .task-name { flex: 1; }
.tree .task-hours { color: #666; font-size: 12px; min-width: 40px; text-align: right; }
.tree .task-actions { display: flex; gap: 2px; opacity: 0; transition: opacity 0.1s; }
.tree .task-row:hover .task-actions, .tree details > summary:hover .task-actions { opacity: 1; }
.tree .task-actions button, .tree details > summary .task-actions button { background: none; border: 1px solid #ddd; border-radius: 3px; cursor: pointer; font-size: 12px; padding: 1px 6px; }
.tree .task-actions button:hover, .tree details > summary .task-actions button:hover { background: #e8e8e8; }
.tree .plan-badge { font-size: 10px; color: #888; margin-left: 4px; }
.tree input[type=checkbox] { width: 15px; height: 15px; cursor: pointer; appearance: none; -webkit-appearance: none; border: 2px solid #888; border-radius: 3px; background: #fff; position: relative; flex-shrink: 0; }
.tree input[type=checkbox]:checked { border-color: #2e7d32; background: #2e7d32; }
.tree input[type=checkbox]:checked::after { content: ''; position: absolute; left: 3px; top: 0px; width: 5px; height: 10px; border: solid #fff; border-width: 0 2px 2px 0; transform: rotate(45deg); }
.tree .edit-input { font-size: 13px; padding: 2px 4px; border: 1px solid #4caf50; border-radius: 3px; width: 120px; }
.tree .edit-input-hours { width: 50px; }
.tree .add-form { margin: 4px 0 4px 32px; display: flex; gap: 6px; align-items: center; }
.tree .add-form input { font-size: 13px; padding: 3px 6px; border: 1px solid #4caf50; border-radius: 3px; }
.tree .add-form button { font-size: 12px; padding: 3px 8px; border: 1px solid #ccc; border-radius: 3px; cursor: pointer; background: #f8f8f8; }
.tree .add-form button:hover { background: #e8e8e8; }
/* 拖拽排序：手柄 + 放置指示线 */
.tree .drag-handle { cursor: grab; color: #bbb; font-size: 13px; padding: 0 3px; user-select: none; line-height: 1; }
.tree .drag-handle:active { cursor: grabbing; }
.tree .drag-node { transition: opacity 0.1s; }
.tree .drag-node.dragging { opacity: 0.35; }
.tree .drag-node.drop-before { box-shadow: inset 0 2px 0 #4caf50; }
.tree .drag-node.drop-after { box-shadow: inset 0 -2px 0 #4caf50; }
</style>"""

GOAL_CSS = """<style>
.goal-board { font-family: 'Times New Roman', Times, 'Songti SC', 'Noto Serif SC', serif; font-size: 14px; }
.goal-board details { margin: 2px 0; }
.goal-board details > summary { list-style: none; cursor: pointer; padding: 6px 8px; border-radius: 4px; display: flex; align-items: center; gap: 6px; background: #f8f8f8; font-weight: 600; }
.goal-board details > summary:hover { background: #ececec; }
.goal-board details > summary::-webkit-details-marker { display: none; }
.goal-board .proj-done-tag { font-size: 11px; color: #999; font-weight: 400; }
.goal-board .goal-count { font-size: 12px; color: #888; font-weight: 400; margin-left: auto; }
.goal-board .goal-item { display: flex; align-items: flex-start; gap: 8px; padding: 6px 8px 6px 24px; border-radius: 4px; }
.goal-board .goal-item:hover { background: #f5f5f5; }
.goal-board .goal-badge { font-size: 11px; padding: 1px 6px; border-radius: 10px; white-space: nowrap; margin-top: 1px; }
.goal-board .status-not_started { background: #eef0f2; color: #666; }
.goal-board .status-in_progress { background: #e3f2fd; color: #1565c0; }
.goal-board .status-completed { background: #e8f5e9; color: #2e7d32; }
.goal-board .goal-main { flex: 1; min-width: 0; }
.goal-board .goal-title { font-weight: 500; cursor: text; }
.goal-board .goal-note { color: #777; font-size: 12px; margin-top: 2px; cursor: text; white-space: pre-wrap; word-break: break-word; }
.goal-board .goal-note.empty { color: #aaa; }
.goal-board .goal-meta { color: #999; font-size: 11px; margin-top: 2px; }
.goal-board .goal-actions { display: flex; gap: 2px; opacity: 0; transition: opacity 0.1s; margin-left: auto; }
.goal-board .goal-item:hover .goal-actions { opacity: 1; }
.goal-board .goal-actions button { background: none; border: 1px solid #ddd; border-radius: 3px; cursor: pointer; font-size: 12px; padding: 1px 6px; white-space: nowrap; }
.goal-board .goal-actions button:hover { background: #e8e8e8; }
.goal-board .edit-note { width: 100%; font-size: 13px; padding: 4px 6px; border: 1px solid #4caf50; border-radius: 3px; font-family: inherit; }
.goal-board .done-group { margin-left: 20px; }
.goal-board .done-group > summary { background: #fafafa; font-weight: 400; font-size: 13px; color: #666; }
</style>"""

TREE_JS = """
function sendCmd(action, payload) {
    var cmdBox = document.getElementById('js_cmd_box');
    var trigger = document.getElementById('js_trigger');
    if (!cmdBox || !trigger) { console.error('Channel not found'); return; }
    var inner = cmdBox.querySelector('textarea') || cmdBox.querySelector('input');
    if (!inner) { console.error('Textarea not found'); return; }
    inner.value = JSON.stringify({action: action, payload: payload});
    inner.dispatchEvent(new Event('input', { bubbles: true }));
    // 同步触发：不用 setTimeout，避免页面在后台时定时器被浏览器节流导致命令丢失
    if (trigger.tagName === 'BUTTON') trigger.click();
    else { var b = trigger.querySelector('button'); if (b) b.click(); }
    // 延迟检查命令执行结果，出错时弹窗提醒
    setTimeout(function pollResult(tries) {
        tries = tries || 0;
        if (tries > 12) return;
        var val = inner.value.trim();
        if (!val) return;
        try {
            var v = JSON.parse(val);
            if (v && v.error) { alert(v.error); inner.value = ''; return; }
        } catch(e) {}
        setTimeout(pollResult, 350, (tries || 0) + 1);
    }, 500);
}
function toggleTask(taskId, checked) {
    sendCmd('toggle_' + (checked ? 'complete' : 'undo'), {task_id: taskId});
}
function confirmDelete(type, id, name) {
    var msg = '确定删除 "' + name + '" ？';
    if (type === 'project_tasks') msg += '\\n（仅删除当前周任务，项目本身保留）';
    else if (type === 'project_plans') msg += '\\n（仅删除当前目标周计划，项目本身保留）';
    else if (type === 'project') msg += ' 将删除该项目及所有任务、计划和目标。';
    else msg += ' 将删除该任务及其所有子任务。';
    if (confirm(msg)) sendCmd('delete_' + type, {id: id});
}
function startEdit(type, id, field) {
    var span = document.getElementById(field + '_' + type + '_' + id);
    if (!span) return;
    var current = span.textContent.trim();
    var input = document.createElement('input');
    input.type = 'text'; input.value = current;
    input.className = 'edit-input' + (field === 'hours' ? ' edit-input-hours' : '');
    span.replaceWith(input); input.focus(); input.select();
    var finished = false;
    var save = function() {
        if (finished) return;
        finished = true;
        var newVal = input.value.trim();
        // 无论是否发送命令，立即恢复 span 显示旧值
        var ns = document.createElement('span');
        ns.id = field + '_' + type + '_' + id;
        ns.textContent = current;
        ns.className = span.className;
        input.replaceWith(ns);
        if (newVal && newVal !== current) sendCmd('edit_' + field, {type: type, id: id, value: newVal});
    };
    input.addEventListener('blur', save);
    input.addEventListener('keydown', function(e) { if (e.key === 'Enter') { e.preventDefault(); save(); } });
}
function startEditHours(type, id) { startEdit(type, id, 'hours'); }
function toggleAddForm(parentType, parentId) {
    var form = document.getElementById('add_form_' + parentType + '_' + parentId);
    if (!form) return;
    if (form.style.display === 'none' || !form.style.display) {
        form.style.display = 'flex';
        var ni = form.querySelector('.add-name'); if (ni) { ni.focus(); ni.value = ''; }
        var hi = form.querySelector('.add-hours'); if (hi) hi.value = '2.0';
    } else { form.style.display = 'none'; }
}
function submitAddSubtask(parentType, parentId) {
    var form = document.getElementById('add_form_' + parentType + '_' + parentId);
    if (!form) return;
    var ni = form.querySelector('.add-name'); var hi = form.querySelector('.add-hours');
    var name = ni ? ni.value.trim() : ''; var hours = hi ? hi.value : '0';
    if (!name) { alert('请输入任务名称'); return; }
    sendCmd('add_subtask', {parent_type: parentType, parent_id: parentId, name: name, hours: parseFloat(hours) || 0});
    form.style.display = 'none';
}
// ── 拖拽排序（仅同一 drag-scope 内：同项目 + 同父任务 + 同周）──
function dragStart(ev) {
    var handle = ev.currentTarget;
    var node = handle.closest('.drag-node');
    if (!node) { ev.preventDefault(); return; }
    window._dragSrc = node;
    window._dragScope = node.getAttribute('data-scope');
    node.classList.add('dragging');
    ev.dataTransfer.effectAllowed = 'move';
    try { ev.dataTransfer.setData('text/plain', node.getAttribute('data-task-id')); } catch (e) {}
}
function dragOver(ev, node) {
    if (!window._dragSrc) return;
    if (node.getAttribute('data-scope') !== window._dragScope) return;  // 跨层级禁止放置
    ev.stopPropagation();
    ev.preventDefault();
    ev.dataTransfer.dropEffect = 'move';
    var rect = node.getBoundingClientRect();
    var before = ev.clientY < rect.top + rect.height / 2;
    clearDropMarks();
    node.classList.add(before ? 'drop-before' : 'drop-after');
    window._dropTarget = node;
    window._dropBefore = before;
}
function clearDropMarks() {
    document.querySelectorAll('.tree .drop-before, .tree .drop-after').forEach(function (n) {
        n.classList.remove('drop-before'); n.classList.remove('drop-after');
    });
}
function dragDrop(ev) {
    ev.preventDefault();
    ev.stopPropagation();
    clearDropMarks();
    var src = window._dragSrc, target = window._dropTarget, scope = window._dragScope;
    if (src && target && scope && src !== target) {
        if (window._dropBefore) target.parentNode.insertBefore(src, target);
        else target.parentNode.insertBefore(src, target.nextSibling);
        // 按 DOM 顺序收集当前层级的全部任务 ID，发给后端重排
        var ids = [];
        document.querySelectorAll(".tree .drag-node[data-scope='" + scope + "']").forEach(function (n) {
            ids.push(Number(n.getAttribute('data-task-id')));
        });
        if (ids.length > 0) sendCmd('reorder', {ids: ids});
    }
    dragEnd();
}
function dragEnd() {
    if (window._dragSrc) window._dragSrc.classList.remove('dragging');
    clearDropMarks();
    window._dragSrc = null; window._dropTarget = null; window._dragScope = null; window._dropBefore = null;
}
"""

# 全局 head HTML（js_cmd/trigger 隐藏 + 树 JS）
COPY_JS = """
var copyTries = 0;
var copyIv = setInterval(function() {
    var btn = document.getElementById('copy-report-btn');
    if (btn) {
        clearInterval(copyIv);
        btn.addEventListener('click', function() {
            var ta = document.querySelector('#report-content textarea');
            if (!ta) return;
            var text = ta.value || '';
            var toast = document.getElementById('copy-toast');
            var show = function() {
                if (toast) { toast.style.display = 'inline'; clearTimeout(toast._tid);
                    toast._tid = setTimeout(function() { toast.style.display = 'none'; }, 2000); }
            };
            if (navigator.clipboard && navigator.clipboard.writeText) {
                navigator.clipboard.writeText(text).then(show).catch(function() {
                    ta.select(); ta.setSelectionRange(0, 99999);
                    document.execCommand('copy'); show();
                });
            } else {
                ta.select(); ta.setSelectionRange(0, 99999);
                document.execCommand('copy'); show();
            }
        });
    }
    if (++copyTries > 100) clearInterval(copyIv);
}, 200);
"""

HIST_JS = """
function histToggleTask(taskId, checked) {
    sendCmd('toggle_' + (checked ? 'complete' : 'undo'), {task_id: taskId});
    setTimeout(function() {
        var sb = document.getElementById('hist-search-btn');
        if (sb) sb.click();
    }, 300);
}
function histEditTask(id) {
    var span = document.getElementById('hname_task_' + id);
    if (!span) return;
    var current = span.getAttribute('data-full') || span.textContent.trim();
    var input = document.createElement('input');
    input.type = 'text'; input.value = current;
    input.className = 'edit-input';
    input.style.width = '160px';
    span.replaceWith(input); input.focus(); input.select();
    var save = function() {
        var newVal = input.value.trim();
        if (newVal && newVal !== current) {
            sendCmd('edit_name', {type: 'task', id: id, value: newVal});
            // 更新显示的文本和 data-full
            var ns = document.createElement('span');
            ns.id = 'hname_task_' + id;
            var escNew = newVal.replace(/'/g, "\\'").replace(/"/g, '&quot;');
            ns.setAttribute('data-full', escNew);
            ns.textContent = newVal.length > 80 ? newVal.slice(0, 80) + '…' : newVal;
            ns.style.cursor = 'text';
            ns.ondblclick = function(){ histEditTask(id); };
            input.replaceWith(ns);
            setTimeout(function() {
                var sb = document.getElementById('hist-search-btn');
                if (sb) sb.click();
            }, 300);
        } else {
            var ns = document.createElement('span');
            ns.id = 'hname_task_' + id;
            ns.textContent = current;
            ns.setAttribute('data-full', current);
            ns.className = span.className;
            input.replaceWith(ns);
        }
    };
    input.addEventListener('blur', save);
    input.addEventListener('keydown', function(e) {
        if (e.key === 'Enter') { e.preventDefault(); save(); }
    });
}
"""

GOAL_JS = """
function goalStart(id) { sendCmd('goal_start', {id: id}); }
function goalFinish(id) { sendCmd('goal_finish', {id: id}); }
function goalUndo(id) { sendCmd('goal_undo', {id: id}); }
function goalDelete(id) {
    if (confirm('确定删除该目标？删除后不可恢复。')) sendCmd('goal_delete', {id: id});
}
function startEditGoalNote(id) {
    var span = document.getElementById('note_goal_' + id);
    if (!span) return;
    var current = span.getAttribute('data-full') || '';
    var ta = document.createElement('textarea');
    ta.value = current;
    ta.className = 'edit-note';
    ta.rows = 3;
    ta.placeholder = '记录卡点、依赖、下一步…（Ctrl/⌘+Enter 保存，Esc 取消）';
    span.replaceWith(ta);
    ta.focus();
    ta.setSelectionRange(ta.value.length, ta.value.length);
    var finished = false;
    var restore = function(text, empty) {
        var ns = document.createElement('span');
        ns.id = 'note_goal_' + id;
        ns.className = 'goal-note' + (empty ? ' empty' : '');
        ns.setAttribute('data-full', text);
        ns.setAttribute('title', empty ? '点击添加备注' : '点击编辑备注');
        ns.setAttribute('onclick', 'startEditGoalNote(' + id + ')');
        ns.textContent = empty ? '＋备注' : (text.length > 80 ? text.slice(0, 80) + '…' : text);
        ta.replaceWith(ns);
    };
    var save = function() {
        if (finished) return;
        finished = true;
        var newVal = ta.value.trim();
        restore(newVal, !newVal);
        if (newVal !== current) sendCmd('goal_note', {id: id, value: newVal});
    };
    var cancel = function() {
        if (finished) return;
        finished = true;
        restore(current, !current);
    };
    ta.addEventListener('blur', save);
    ta.addEventListener('keydown', function(e) {
        if (e.key === 'Escape') { e.preventDefault(); cancel(); }
        else if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); save(); }
    });
}
function setProjectStatus(id, status) {
    if (status === 'completed' && !confirm('确定把该项目标记为已完成？\\n历史任务、计划和目标都会保留，只是不再出现在新增任务的下拉中。')) return;
    sendCmd('project_status', {id: id, status: status});
}
"""

HEAD_HTML = f"""<style>#js_cmd_box,#js_trigger{{position:fixed;left:-9999px;top:-9999px;width:1px;height:1px;opacity:0;pointer-events:none}}</style>
<script>{TREE_JS}</script>
<script>{COPY_JS}</script>
<script>{HIST_JS}</script>
<script>{GOAL_JS}</script>"""
HEAD_CSS = """
* { font-family: 'Times New Roman', Times, 'Songti SC', 'Noto Serif SC', serif !important; }
.warning-box{background:#fff3cd;border:1px solid #ffc107;color:#856404;padding:8px 12px;border-radius:4px;margin:8px 0}
/* 通用 checkbox 勾选样式（兼顾历史页面） */
input.hist-cb { width:15px; height:15px; cursor:pointer; appearance:none; -webkit-appearance:none; border:2px solid #888; border-radius:3px; background:#fff; position:relative; vertical-align:middle; flex-shrink:0; }
input.hist-cb:checked { border-color:#2e7d32; background:#2e7d32; }
input.hist-cb:checked::after { content:''; position:absolute; left:3px; top:0px; width:5px; height:10px; border:solid #fff; border-width:0 2px 2px 0; transform:rotate(45deg); }
/* export-md-box 隐藏但保留在 DOM 中 */
#export-md-box { position:fixed; left:-9999px; top:-9999px; width:1px; height:1px; opacity:0; pointer-events:none; }
#export-md-box textarea { width:1px; height:1px; }
"""

# ═══════════════════════════ 树渲染 ═══════════════════════════
def _render_task_node(task, indent=12):
    """递归渲染一个任务及其所有子任务"""
    parts = []
    tid = task.id
    checked = 'checked' if task.status == 'completed' else ''
    done_class = 'done' if task.status == 'completed' else ''
    hours_str = f"{task.hours}h" if task.hours is not None else "-"
    desc = task.description.replace("'", "\\'").replace('"', '&quot;')

    # 拖拽作用域：同项目 + 同父任务 + 同周，只有同 scope 的节点之间可互相排序
    scope = f"{task.project_id}:{task.parent_id}:{task.week_start}:{task.week_end}"
    handle = (
        f'<span class="drag-handle" draggable="true" title="按住拖动排序" '
        f'ondragstart="dragStart(event)" ondragend="dragEnd()"'
        f'onclick="event.stopPropagation()">⠿</span>'
    )
    drop_attrs = f'ondragover="dragOver(event,this)" ondrop="dragDrop(event)"'

    # 加载子任务（按 sort_order 排序）
    children = sorted(
        task.children, key=lambda c: (c.sort_order, c.created_at or datetime.min)
    ) if task.children else []
    active_children = [c for c in children if not c.is_deleted]
    has_children = len(active_children) > 0

    if has_children:
        # 父任务：用 details/summary 包裹，不显示复选框
        parts.append(
            f'<details open class="drag-node" data-task-id="{tid}" data-scope="{scope}" '
            f'{drop_attrs} style="margin-left:{indent}px">'
        )
        parts.append(
            f'<summary style="list-style:none;cursor:pointer;padding:4px 8px;border-radius:4px;display:flex;align-items:center;gap:4px">'
            f'{handle}'
            f'<span style="font-size:10px;width:14px;color:#888">▶</span>'
            f'<span class="task-name" id="name_task_{tid}" style="font-weight:500">{desc}</span>'
            f'<span class="task-hours" id="hours_task_{tid}" style="cursor:pointer" '
            f'onclick="event.stopPropagation();startEditHours(\'task\',{tid})" title="修改工时">{hours_str}</span>'
            f'<span class="task-actions" style="margin-left:auto">'
            f'<button onclick="event.stopPropagation();toggleAddForm(\'task\',{tid})" title="新增子任务">+子</button>'
            f'<button onclick="event.stopPropagation();startEdit(\'task\',{tid},\'name\')" title="编辑">✏</button>'
            f'<button onclick="event.stopPropagation();confirmDelete(\'task\',{tid},\'{desc[:20]}\')" title="删除">🗑</button>'
            f'</span></summary>'
        )
        parts.append(
            f'<div class="add-form" id="add_form_task_{tid}" style="display:none;margin-left:{indent+20}px">'
            f'<input class="add-name" placeholder="子任务名称" style="width:180px">'
            f'<input class="add-hours" type="number" step="0.5" min="0" value="2.0" style="width:60px" title="工时(h)">'
            f'<button onclick="submitAddSubtask(\'task\',{tid})">添加</button>'
            f'<button onclick="toggleAddForm(\'task\',{tid})">取消</button></div>'
        )
        for child in active_children:
            parts.append(_render_task_node(child, indent + 20))
        parts.append('</details>')
    else:
        # 叶子任务：显示复选框
        parts.append(
            f'<div class="task-row drag-node {done_class}" id="row_task_{tid}" '
            f'data-task-id="{tid}" data-scope="{scope}" {drop_attrs} style="margin-left:{indent}px">'
            f'{handle}'
            f'<input type="checkbox" id="cb_task_{tid}" {checked} '
            f'onchange="toggleTask({tid}, this.checked)">'
            f'<span class="task-name" id="name_task_{tid}">{desc}</span>'
            f'<span class="task-hours" id="hours_task_{tid}" style="cursor:pointer" '
            f'onclick="startEditHours(\'task\',{tid})" title="修改工时">{hours_str}</span>'
            f'<span class="task-actions">'
            f'<button onclick="toggleAddForm(\'task\',{tid})" title="新增子任务">+子</button>'
            f'<button onclick="startEdit(\'task\',{tid},\'name\')" title="编辑">✏</button>'
            f'<button onclick="confirmDelete(\'task\',{tid},\'{desc[:20]}\')" title="删除">🗑</button>'
            f'</span>'
            f'<div class="add-form" id="add_form_task_{tid}" style="display:none">'
            f'<input class="add-name" placeholder="子任务名称" style="width:180px">'
            f'<input class="add-hours" type="number" step="0.5" min="0" value="2.0" style="width:60px" title="工时(h)">'
            f'<button onclick="submitAddSubtask(\'task\',{tid})">添加</button>'
            f'<button onclick="toggleAddForm(\'task\',{tid})">取消</button></div>'
            f'</div>'
        )
    return "".join(parts)


def _render_current_week_tree(ws, we):
    """渲染本周任务树（支持 task.parent_id 嵌套）"""
    s = _s()
    try:
        all_tasks = s.query(Task).filter(
            Task.week_start == ws, Task.week_end == we, Task.is_deleted == False,
        ).options(joinedload(Task.project), joinedload(Task.children)).order_by(Task.sort_order.asc(), Task.created_at.asc()).all()
    finally:
        s.close()

    # 按项目分组，只统计叶子任务工时（避免父子重复计算）
    proj_map = {}
    for t in all_tasks:
        pid = t.project_id
        if pid not in proj_map:
            proj_map[pid] = {"project": t.project, "tasks": [], "total_hours": 0.0}
        proj_map[pid]["tasks"].append(t)
        # 只统计叶子任务（无未删除子任务）的工时
        active_children = [c for c in (t.children or []) if not c.is_deleted]
        if not active_children and t.hours:
            proj_map[pid]["total_hours"] += t.hours

    if not proj_map:
        return TREE_CSS + '<div class="tree"><div style="color:#888;padding:20px;text-align:center">本周暂无任务</div></div>'

    parts = [TREE_CSS, '<div class="tree">']
    for g in proj_map.values():
        proj, all_t, total_h = g["project"], g["tasks"], round(g["total_hours"], 1)
        pid = proj.id
        top_tasks = sorted(
            [t for t in all_t if t.parent_id is None],
            key=lambda t: (t.sort_order, t.created_at or datetime.min),
        )
        pname = proj.name.replace("'", "\\'")

        parts.append('<details open>')
        parts.append(
            f'<summary class="proj-summary">'
            f'<span id="name_project_{pid}">📁 {proj.name}</span>'
            f' <span id="hours_project_{pid}" style="color:#666;font-size:12px">({total_h}h)</span>'
            f'<span class="task-actions" style="margin-left:auto;opacity:1">'
            f'<button onclick="toggleAddForm(\'project\',{pid})" title="新增顶层任务">+</button>'
            f'<button onclick="confirmDelete(\'project_tasks\',{pid},\'{pname} 的本周任务\')" title="删除本周该项目下所有任务">🗑</button>'
            f'</span></summary>'
        )
        parts.append(
            f'<div class="add-form" id="add_form_project_{pid}" style="display:none">'
            f'<input class="add-name" placeholder="任务名称" style="width:200px">'
            f'<input class="add-hours" type="number" step="0.5" min="0" value="2.0" style="width:60px" title="工时(h)">'
            f'<button onclick="submitAddSubtask(\'project\',{pid})">添加</button>'
            f'<button onclick="toggleAddForm(\'project\',{pid})">取消</button></div>'
        )
        for t in top_tasks:
            parts.append(_render_task_node(t, indent=12))
        parts.append('</details>')
    parts.append('</div>')
    return "".join(parts)


def _render_plan_tree(pws, pwe):
    """渲染下周计划树"""
    s = _s()
    try:
        grouped = get_plans_grouped_by_project(s, pws, pwe)
    finally:
        s.close()
    if not grouped:
        return TREE_CSS + '<div class="tree"><div style="color:#888;padding:20px;text-align:center">暂无计划</div></div>'
    parts = [TREE_CSS, '<div class="tree">']
    for g in grouped.values():
        proj, plans = g["project"], g["plans"]
        pid = proj.id
        pname = proj.name.replace("'", "\\'")
        parts.append('<details open>')
        parts.append(
            f'<summary class="proj-summary" style="background:#fafafa">'
            f'<span id="name_project_{pid}">📁 {proj.name}</span>'
            f' <span style="color:#999;font-size:11px">📅 计划</span>'
            f'<span class="task-actions" style="margin-left:auto;opacity:1">'
            f'<button onclick="toggleAddForm(\'project\',{pid})" title="新增计划">+</button>'
            f'<button onclick="confirmDelete(\'project_plans\',{pid},\'{pname} 的当前计划\')" title="删除当前计划周该项目下所有计划">🗑</button>'
            f'</span></summary>'
        )
        parts.append(
            f'<div class="add-form" id="add_form_project_{pid}" style="display:none">'
            f'<input class="add-name" placeholder="计划名称" style="width:250px">'
            f'<button onclick="submitAddSubtask(\'project\',{pid})">添加</button>'
            f'<button onclick="toggleAddForm(\'project\',{pid})">取消</button></div>'
        )
        for p in plans:
            badge = ' <span class="plan-badge">✓已同步</span>' if p.is_synced else ''
            pdesc = p.description[:20].replace("'", "\\'")
            parts.append(
                f'<div class="task-row" id="row_plan_{p.id}" style="margin-left:12px">'
                f'<span style="width:15px"></span>'
                f'<span class="task-name" id="name_plan_{p.id}">○ {p.description}{badge}</span>'
                f'<span class="task-actions">'
                f'<button onclick="startEdit(\'plan\',{p.id},\'name\')" title="编辑">✏</button>'
                f'<button onclick="confirmDelete(\'plan\',{p.id},\'{pdesc}\')" title="删除">🗑</button>'
                f'</span></div>'
            )
        parts.append('</details>')
    parts.append('</div>')
    return "".join(parts)


# ═══════════════════════════ 目标看板渲染 ═══════════════════════════
GOAL_BADGES = {
    GOAL_NOT_STARTED: ("⏳ 未开始", "status-not_started"),
    GOAL_IN_PROGRESS: ("🔄 进行中", "status-in_progress"),
    GOAL_COMPLETED: ("✅ 已完成", "status-completed"),
}


def _esc(text) -> str:
    """HTML 转义（属性值与文本通用）"""
    return html_lib.escape(str(text or ""), quote=True)


def _goal_meta(goal) -> str:
    """目标的创建/开始/完成时间提示"""
    if goal.status == GOAL_COMPLETED:
        started = f"开始 {goal.started_at:%Y-%m-%d} · " if goal.started_at else ""
        return f"{started}完成 {goal.completed_at:%Y-%m-%d}" if goal.completed_at else started.rstrip(" ·")
    if goal.status == GOAL_IN_PROGRESS:
        return f"开始于 {goal.started_at:%Y-%m-%d}" if goal.started_at else ""
    return f"创建于 {goal.created_at:%Y-%m-%d}" if goal.created_at else ""


def _render_goal_row(goal) -> str:
    """渲染一条目标：状态徽章 + 名称 + 备注 + 操作按钮"""
    gid = goal.id
    label, cls = GOAL_BADGES.get(goal.status, (goal.status, ""))
    title = _esc(goal.title)

    note = (goal.note or "").strip()
    note_short = note if len(note) <= 80 else note[:80] + "…"
    note_html = _esc(note_short) if note else "＋备注"
    note_cls = "goal-note" if note else "goal-note empty"
    note_title = "点击编辑备注" if note else "点击添加备注"

    if goal.status == GOAL_NOT_STARTED:
        actions = f'<button onclick="goalStart({gid})" title="标记为进行中">▶ 开始</button>'
    elif goal.status == GOAL_IN_PROGRESS:
        actions = f'<button onclick="goalFinish({gid})" title="标记为已完成">■ 结束</button>'
    else:
        actions = f'<button onclick="goalUndo({gid})" title="撤销完成，回到进行中">↩ 撤销</button>'
    actions += (
        f'<button onclick="startEdit(\'goal\',{gid},\'name\')" title="编辑名称">✏</button>'
        f'<button onclick="goalDelete({gid})" title="删除目标">🗑</button>'
    )

    meta = _goal_meta(goal)
    meta_html = f'<div class="goal-meta">{meta}</div>' if meta else ""
    return (
        f'<div class="goal-item" id="row_goal_{gid}">'
        f'<span class="goal-badge {cls}">{label}</span>'
        f'<div class="goal-main">'
        f'<span class="goal-title" id="name_goal_{gid}" title="{title}">{title}</span>'
        f'<div class="{note_cls}" id="note_goal_{gid}" data-full="{_esc(note)}" '
        f'title="{note_title}" onclick="startEditGoalNote({gid})">{note_html}</div>'
        f'{meta_html}'
        f'</div>'
        f'<span class="goal-actions">{actions}</span>'
        f'</div>'
    )


def _render_goal_board():
    """
    渲染目标看板。

    返回:
        (summary_markdown, board_html)
    """
    s = _s()
    try:
        grouped = get_goals_grouped_by_project(s)
        counts = count_goals_by_status(s)
        projects = list_projects(s)
    finally:
        s.close()

    total = sum(counts.values())
    summary = (
        f'🎯 共 **{total}** 个目标 &nbsp;|&nbsp; '
        f'🔄 进行中 **{counts.get(GOAL_IN_PROGRESS, 0)}** &nbsp;|&nbsp; '
        f'⏳ 未开始 **{counts.get(GOAL_NOT_STARTED, 0)}** &nbsp;|&nbsp; '
        f'✅ 已完成 **{counts.get(GOAL_COMPLETED, 0)}**'
    )
    if not grouped:
        empty = (
            '<div class="tree goal-board"><div style="color:#888;padding:20px;text-align:center">'
            '暂无目标，先在上方新增一个吧</div></div>'
        )
        return summary, GOAL_CSS + empty

    parts = [GOAL_CSS, '<div class="tree goal-board">']
    for project in projects:  # 按项目创建时间排序
        g = grouped.get(project.id)
        if not g:
            continue
        active = [x for x in g["goals"] if x.status != GOAL_COMPLETED]
        done = [x for x in g["goals"] if x.status == GOAL_COMPLETED]
        done_tag = ' <span class="proj-done-tag">（项目已完成）</span>' if not project.is_active else ''
        count_text = f'进行中 {g["in_progress"]} · 已完成 {g["completed"]}'

        parts.append('<details open>')
        parts.append(
            f'<summary>📁 {_esc(project.name)}{done_tag}'
            f'<span class="goal-count">{count_text}</span></summary>'
        )
        for goal in active:
            parts.append(_render_goal_row(goal))
        if done:
            parts.append(f'<details class="done-group"><summary>✅ 已完成（{len(done)}）</summary>')
            for goal in done:
                parts.append(_render_goal_row(goal))
            parts.append('</details>')
        parts.append('</details>')
    parts.append('</div>')
    return summary, "".join(parts)


# ═══════════════════════════ 构建应用 ═══════════════════════════
def build_app():
    dws, dwe = _default_week()
    dpws, dpwe = get_default_next_week()

    with gr.Blocks(title="个人周报助手", theme=gr.themes.Soft(), head=HEAD_HTML, css=HEAD_CSS) as app:

        ws_state = gr.State(dws)
        we_state = gr.State(dwe)
        pws_state = gr.State(dpws)
        pwe_state = gr.State(dpwe)
        custom_h_state = gr.State(None)
        tab_state = gr.State("current")

        gr.Markdown("# 📊 个人周报助手")

        # ═══════════════ Tab 1: 任务看板 ═══════════════
        with gr.TabItem("🏠 任务看板"):
            with gr.Row():
                ws_tb = gr.Textbox(label="起始日期", value=_fmt(dws), scale=2)
                we_tb = gr.Textbox(label="结束日期", value=_fmt(dwe), scale=2)
                switch_btn = gr.Button("切换周期", scale=1, variant="secondary")
            sync_tip = gr.Markdown("")

            with gr.Row():
                tab_current_btn = gr.Button("📋 本周任务", variant="primary", scale=1)
                tab_plan_btn = gr.Button("📅 下周计划", variant="secondary", scale=1)

            hours_md = gr.Markdown("")
            warning_md = gr.Markdown("")

            with gr.Row():
                _saved_default_h = _default_total_hours()
                custom_h_num = gr.Number(label=f"自定义总工时（留空=已保存默认 {_saved_default_h}h）", value=None, precision=1, minimum=0, step=0.5, scale=3)
                apply_h_btn = gr.Button("应用", scale=1, variant="secondary")

            with gr.Accordion("➕ 新增任务", open=False):
                with gr.Row():
                    add_proj_dd = gr.Dropdown(label="项目", choices=_proj_choices(), scale=2, interactive=True)
                    add_name_tb = gr.Textbox(label="任务描述", scale=3)
                    add_hours_num = gr.Number(label="工时(h)", value=2.0, precision=1, minimum=0, step=0.5, scale=1)
                    add_btn = gr.Button("添加", scale=1, variant="primary")
                add_msg = gr.Markdown("")

            with gr.Row(visible=False) as plan_week_row:
                plan_ws_tb = gr.Textbox(label="目标周起始", value=_fmt(dpws), scale=2)
                plan_we_tb = gr.Textbox(label="目标周结束", value=_fmt(dpwe), scale=2)
                apply_plan_week_btn = gr.Button("应用目标周", scale=1, variant="secondary")
            plan_week_msg = gr.Markdown("")

            with gr.Row(visible=False) as sync_row:
                sync_btn = gr.Button("⬇ 同步计划到本周任务", variant="secondary")
                sync_msg = gr.Markdown("")

            tree_html = gr.HTML("")
            js_cmd = gr.Textbox(visible=True, elem_id="js_cmd_box")
            js_trigger = gr.Button(".", visible=True, elem_id="js_trigger")

            gr.Markdown("---")
            gr.Markdown("### 📝 生成周报")
            report_btn = gr.Button("🤖 生成周报", variant="primary")
            report_out = gr.Textbox(label="周报内容", lines=10, max_lines=25, interactive=False, elem_id="report-content")
            report_msg = gr.HTML("")
            # 复制按钮 — 永久显示在周报内容右下方
            gr.HTML("""
            <div style="text-align:right;margin-top:-8px;margin-bottom:12px">
              <button id="copy-report-btn"
                      style="cursor:pointer;padding:3px 12px;border:1px solid #888;border-radius:4px;
                             background:#fff;font-size:12px;color:#333">
                📋 复制周报
              </button>
              <span id="copy-toast" style="display:none;background:#323232;color:#fff;padding:4px 10px;
                                        border-radius:4px;font-size:12px;margin-left:8px">
                ✅ 已复制到剪贴板
              </span>
            </div>
            """)

        # ═══════════════ Tab 2: 目标看板 ═══════════════
        with gr.TabItem("🎯 目标看板") as goal_tab:
            goal_summary_md = gr.Markdown("")
            with gr.Accordion("➕ 新增目标", open=True):
                with gr.Row():
                    goal_proj_dd = gr.Dropdown(label="项目（必选）", choices=_active_proj_choices(), scale=2, interactive=True)
                    goal_title_tb = gr.Textbox(label="目标名称", scale=3)
                    goal_add_btn = gr.Button("添加", scale=1, variant="primary")
                goal_note_tb = gr.Textbox(label="备注（可选，可记录卡点）", lines=2, max_lines=4)
                goal_msg = gr.Markdown("")
            goal_html = gr.HTML("")
            gr.Markdown("💡 目标不受周时间约束，永久保留；状态只有「未开始 → 进行中 → 已完成」，需手动开始或结束。点击备注区域可随时编辑卡点。")

        # ═══════════════ Tab 3: 历史任务 ═══════════════
        with gr.TabItem("📋 历史任务"):
            with gr.Row():
                h_ws_tb = gr.Textbox(label="周起始", placeholder="2026-01-01", scale=2)
                h_we_tb = gr.Textbox(label="周结束", placeholder="2026-12-31", scale=2)
                h_proj_dd = gr.Dropdown(label="项目", choices=[""] + _proj_choices(), scale=2)
                h_status_dd = gr.Dropdown(label="状态", choices=["全部", "pending", "completed"], value="全部", scale=1)
                h_kw_tb = gr.Textbox(label="关键词", scale=2)
                h_search_btn = gr.Button("🔍 查询", scale=1, variant="primary", elem_id="hist-search-btn")
                export_btn = gr.Button("📋 导出 Markdown", scale=1, variant="secondary", elem_id="hist-export-btn")
            hist_html = gr.HTML("")
            export_md_box = gr.Textbox(visible=True, elem_id="export-md-box", container=False)
            export_toast = gr.HTML("")

        # ═══════════════ Tab 3: 设置 ═══════════════
        with gr.TabItem("⚙ 设置"):
            gr.Markdown("### 项目管理")
            proj_table_html = gr.HTML("")
            with gr.Row():
                new_proj_tb = gr.Textbox(label="新建项目名称", scale=3)
                create_proj_btn = gr.Button("+ 创建", scale=1, variant="primary")
            with gr.Row():
                rename_proj_dd = gr.Dropdown(label="选择项目", choices=_proj_choices(), scale=3)
                rename_proj_tb = gr.Textbox(label="新名称", scale=3)
                rename_proj_btn = gr.Button("✎ 重命名", scale=1, variant="secondary")
            with gr.Row():
                del_proj_dd = gr.Dropdown(label="选择项目", choices=_proj_choices(), scale=3)
                del_proj_btn = gr.Button("🗑 删除", scale=1, variant="stop")
            gr.Markdown('<span style="font-size:11px;color:#999">删除项目会同时移除该项目下的任务、计划和目标，不可恢复（日常只需「标记完成」即可保留历史数据）。</span>')
            proj_msg = gr.Markdown("")
            gr.Markdown("### 默认设置")
            with gr.Row():
                default_h_num = gr.Number(label="每周默认总工时", value=_default_total_hours(), precision=1, minimum=0, step=0.5, scale=2)
                save_set_btn = gr.Button("💾 保存", scale=1, variant="primary")
            set_msg = gr.Markdown("")
            db_path = Path("data/todo.db")
            gr.Markdown(f"数据库: `{db_path.absolute()}` | 大小: {db_path.stat().st_size / 1024:.0f} KB" if db_path.exists() else "数据库: 未创建")

        # ═══════════════ 刷新函数 ═══════════════
        def refresh_tree(ws_d, we_d, pws_d, pwe_d, custom_h, active_tab):
            if not all([ws_d, we_d, pws_d, pwe_d]):
                return "", "", "", gr.update(), gr.update()
            default_h = _default_total_hours()
            total_h = custom_h if custom_h is not None else default_h
            pc = _active_proj_choices()  # 已完成项目不出现在新增任务下拉中
            if active_tab == "current":
                s = _s()
                try:
                    allocated = get_week_total_hours(s, ws_d, we_d)
                    completed = get_week_completed_hours(s, ws_d, we_d)
                finally: s.close()
                remaining = round(total_h - allocated, 1)
                hours_text = f"总工时: **{total_h}h** | 已分配: **{allocated}h** | 已完成: **{completed}h** | 剩余: **{remaining}h**"
                warning = f'<div class="warning-box">⚠ 已超工时 **{abs(remaining)}h**，超出 {total_h}h</div>' if remaining < 0 else ""
                tree = _render_current_week_tree(ws_d, we_d)
            else:
                hours_text = f"📅 下周计划 | 总工时: **{total_h}h**（计划阶段不统计工时）"
                warning = ""
                tree = _render_plan_tree(pws_d, pwe_d)
            return tree, hours_text, warning, gr.update(choices=pc, value=None), gr.update(choices=pc, value=None)

        TREE_OUT = [tree_html, hours_md, warning_md, add_proj_dd, add_proj_dd]
        FULL_IN = [ws_state, we_state, pws_state, pwe_state, custom_h_state, tab_state]

        # ── 目标看板刷新 ──
        def refresh_goals(selected_proj=None):
            summary, board = _render_goal_board()
            pc = _active_proj_choices()
            return summary, board, gr.update(choices=pc, value=selected_proj if selected_proj in pc else None)

        GOAL_OUT = [goal_summary_md, goal_html, goal_proj_dd]

        # ── 项目管理刷新（提前定义，供 JS 命令链复用）──
        def _html_projects():
            s = _s()
            try: projects = list_projects(s)
            finally: s.close()
            if not projects: return '<div style="color:#888;padding:10px">暂无项目</div>'
            rows = []
            for p in projects:
                if p.is_active:
                    status_cell = '<span style="color:#2e7d32">🔄 进行中</span>'
                    action = (f'<button onclick="setProjectStatus({p.id},\'completed\')" '
                              f'style="background:none;border:1px solid #ddd;border-radius:3px;cursor:pointer;'
                              f'font-size:11px;padding:1px 6px">标记完成</button>')
                else:
                    status_cell = '<span style="color:#888">✅ 已完成</span>'
                    action = (f'<button onclick="setProjectStatus({p.id},\'active\')" '
                              f'style="background:none;border:1px solid #ddd;border-radius:3px;cursor:pointer;'
                              f'font-size:11px;padding:1px 6px">重新启用</button>')
                rows.append(
                    f'<tr><td style="padding:4px 8px">{_esc(p.name)}</td>'
                    f'<td style="padding:4px 8px;font-size:12px">{status_cell}</td>'
                    f'<td style="padding:4px 8px;text-align:right">{action}</td>'
                    f'<td style="font-size:11px;color:#888;padding:4px 8px">{p.created_at.strftime("%Y-%m-%d")}</td></tr>'
                )
            return (
                '<table width="100%" style="border-collapse:collapse"><tr style="background:#f5f5f5">'
                '<th style="text-align:left;padding:4px 8px">名称</th>'
                '<th style="text-align:left;padding:4px 8px;font-size:11px">状态</th>'
                '<th style="text-align:left;padding:4px 8px;font-size:11px">操作</th>'
                '<th style="text-align:left;padding:4px 8px;font-size:11px">创建时间</th>'
                '</tr>' + "".join(rows) + '</table>'
            )

        def refresh_proj_ui():
            pc = _proj_choices()
            return (_html_projects(), gr.update(choices=pc, value=None), gr.update(choices=pc, value=None))

        PROJ_OUT = [proj_table_html, rename_proj_dd, del_proj_dd]

        # ═══════════════ 事件绑定 ═══════════════
        def switch_to_current():
            return "current", gr.update(variant="primary"), gr.update(variant="secondary"), gr.update(visible=False), gr.update(visible=False)
        def switch_to_plan():
            return "plan", gr.update(variant="secondary"), gr.update(variant="primary"), gr.update(visible=True), gr.update(visible=True)

        tab_current_btn.click(switch_to_current, outputs=[tab_state, tab_current_btn, tab_plan_btn, plan_week_row, sync_row]).then(refresh_tree, inputs=FULL_IN, outputs=TREE_OUT)
        tab_plan_btn.click(switch_to_plan, outputs=[tab_state, tab_current_btn, tab_plan_btn, plan_week_row, sync_row]).then(refresh_tree, inputs=FULL_IN, outputs=TREE_OUT)

        def handle_switch(ws_s, we_s):
            ws = _parse(ws_s); we = _parse(we_s)
            if not ws or not we: return ws_s, we_s, _fmt(get_default_next_week()[0]), _fmt(get_default_next_week()[1]), None, ""
            nws = ws + timedelta(days=7); nwe = we + timedelta(days=7)
            return _fmt(ws), _fmt(we), _fmt(nws), _fmt(nwe), None, ""
        switch_btn.click(handle_switch, inputs=[ws_tb, we_tb], outputs=[ws_tb, we_tb, plan_ws_tb, plan_we_tb, custom_h_state, sync_tip]).then(
            lambda ws_s, we_s, pws_s, pwe_s: (_parse(ws_s), _parse(we_s), _parse(pws_s), _parse(pwe_s)),
            inputs=[ws_tb, we_tb, plan_ws_tb, plan_we_tb], outputs=[ws_state, we_state, pws_state, pwe_state],
        ).then(refresh_tree, inputs=FULL_IN, outputs=TREE_OUT)

        def handle_apply_custom_hours(hours):
            """应用自定义工时：写入 DB 持久化 + 更新内存 state，重启后仍生效。
            传入 None 或 0 时不写 DB，仅清空内存覆盖（回退到 DB 默认值）。"""
            if hours and hours > 0:
                s = _s()
                try:
                    r = s.query(Setting).filter(Setting.key == "total_hours_per_week").first()
                    if r: r.value = str(hours); r.updated_at = datetime.now()
                    else: s.add(Setting(key="total_hours_per_week", value=str(hours)))
                    s.commit()
                finally: s.close()
                return hours
            return None
        apply_h_btn.click(handle_apply_custom_hours, inputs=[custom_h_num], outputs=[custom_h_state]).then(refresh_tree, inputs=FULL_IN, outputs=TREE_OUT)

        def handle_apply_plan_week(pws_s, pwe_s):
            pws = _parse(pws_s); pwe = _parse(pwe_s)
            if not pws or not pwe: return pws_s, pwe_s, "❌ 日期格式错误"
            return _fmt(pws), _fmt(pwe), ""
        apply_plan_week_btn.click(handle_apply_plan_week, inputs=[plan_ws_tb, plan_we_tb], outputs=[plan_ws_tb, plan_we_tb, plan_week_msg]).then(
            lambda pws_s, pwe_s: (_parse(pws_s), _parse(pwe_s)), inputs=[plan_ws_tb, plan_we_tb], outputs=[pws_state, pwe_state],
        ).then(refresh_tree, inputs=FULL_IN, outputs=TREE_OUT)

        def handle_sync(ws_d, we_d):
            s = _s()
            try: cnt = sync_plans_to_tasks(s, ws_d, we_d); return f"✅ 已同步 {cnt} 条计划"
            except ValueError as e: return f"❌ {e}"
            finally: s.close()
        sync_btn.click(handle_sync, inputs=[ws_state, we_state], outputs=[sync_msg]).then(refresh_tree, inputs=FULL_IN, outputs=TREE_OUT)

        # ── JS 命令处理 ──
        def handle_js_command(cmd_json, ws_d, we_d, pws_d, pwe_d, custom_h, active_tab):
            if not cmd_json: return ""
            try: cmd = json.loads(cmd_json)
            except: return ""
            action = cmd.get("action", ""); payload = cmd.get("payload", {})
            s = _s()
            try:
                if action == "toggle_complete": complete_task(s, payload["task_id"])
                elif action == "toggle_undo": undo_complete_task(s, payload["task_id"])
                elif action == "delete_project_tasks":
                    # 仅删除当前周该项目下所有任务，不删项目本身
                    tasks = s.query(Task).filter(
                        Task.project_id == payload["id"],
                        Task.week_start == ws_d, Task.week_end == we_d,
                        Task.is_deleted == False, Task.parent_id == None,
                    ).all()
                    for t in tasks:
                        delete_task(s, t.id)  # 级联软删除子任务
                elif action == "delete_project_plans":
                    # 仅删除目标周该项目下所有计划，不删项目本身
                    s.query(NextWeekPlan).filter(
                        NextWeekPlan.project_id == payload["id"],
                        NextWeekPlan.week_start == pws_d, NextWeekPlan.week_end == pwe_d,
                    ).delete()
                    s.commit()
                elif action == "delete_task":
                    delete_task(s, payload["id"])
                elif action == "reorder":
                    reorder_tasks(s, [int(x) for x in payload["ids"]])
                elif action == "delete_plan": delete_plan(s, payload["id"])
                elif action == "edit_name":
                    if payload["type"] == "project": update_project(s, payload["id"], payload["value"])
                    elif payload["type"] == "task": update_task(s, payload["id"], description=payload["value"])
                    elif payload["type"] == "plan": update_plan(s, payload["id"], description=payload["value"])
                    elif payload["type"] == "goal": update_goal(s, payload["id"], title=payload["value"])
                elif action == "edit_hours":
                    if payload["type"] == "task":
                        update_task(s, payload["id"], hours=validate_hours(float(payload["value"])))
                elif action == "add_subtask":
                    pt = payload["parent_type"]; pid = payload["parent_id"]
                    name = payload["name"]; vh = validate_hours(float(payload.get("hours", 0))) if payload.get("hours") else None
                    if pt == "project":
                        if active_tab == "current": create_task(s, pid, name, vh, ws_d, we_d)
                        else: create_plan(s, pid, name, pws_d, pwe_d)
                    elif pt == "task":
                        task = get_task(s, pid)
                        if task:
                            if active_tab == "current": create_task(s, task.project_id, name, vh, ws_d, we_d, parent_id=pid)
                # ── 目标看板 ──
                elif action == "goal_start": start_goal(s, payload["id"])
                elif action == "goal_finish": complete_goal(s, payload["id"])
                elif action == "goal_undo": undo_complete_goal(s, payload["id"])
                elif action == "goal_delete": delete_goal(s, payload["id"])
                elif action == "goal_note": update_goal(s, payload["id"], note=payload.get("value", ""))
                # ── 项目状态 ──
                elif action == "project_status":
                    update_project_status(s, payload["id"], payload["status"])
            except ValueError as e:
                logger.warning(f"JS cmd 校验失败 ({action}): {e}")
                return json.dumps({"error": str(e)})
            except Exception as e:
                logger.exception(f"JS cmd 失败: {action}")
                return json.dumps({"error": f"操作失败: {e}"})
            finally: s.close()
            return ""

        js_trigger.click(handle_js_command, inputs=[js_cmd, ws_state, we_state, pws_state, pwe_state, custom_h_state, tab_state], outputs=[js_cmd]).then(refresh_tree, inputs=FULL_IN, outputs=TREE_OUT).then(refresh_goals, inputs=[goal_proj_dd], outputs=GOAL_OUT).then(refresh_proj_ui, outputs=PROJ_OUT)

        # ── 全局新增任务 ──
        def handle_global_add(proj, name, hours, ws_d, we_d, pws_d, pwe_d, active_tab):
            if not proj: return "❌ 请选择项目", "", None
            if not name or not name.strip(): return "❌ 描述不能为空", "", None
            pid = _proj_id(proj)
            if not pid: return "❌ 项目不存在", "", None
            try: vh = validate_hours(float(hours)) if hours is not None else None
            except ValueError as e: return f"❌ {e}", "", None
            s = _s()
            try:
                if active_tab == "current": create_task(s, pid, name.strip(), vh, ws_d, we_d)
                else: create_plan(s, pid, name.strip(), pws_d, pwe_d)
                return "✅ 已添加", "", None
            except ValueError as e: return f"❌ {e}", "", None
            finally: s.close()
        add_btn.click(handle_global_add, inputs=[add_proj_dd, add_name_tb, add_hours_num, ws_state, we_state, pws_state, pwe_state, tab_state], outputs=[add_msg, add_name_tb, add_hours_num]).then(refresh_tree, inputs=FULL_IN, outputs=TREE_OUT)

        # ── 目标看板新增 ──
        def handle_add_goal(proj, title, note):
            if not proj:
                return "❌ 请选择项目（若无可选项目，请先在设置中创建或重新启用项目）", title or "", note or ""
            pid = _proj_id(proj)
            if not pid: return "❌ 项目不存在", title or "", note or ""
            s = _s()
            try:
                create_goal(s, pid, title, note)
                return "✅ 已添加", "", ""
            except ValueError as e: return f"❌ {e}", title or "", note or ""
            finally: s.close()
        goal_add_btn.click(
            handle_add_goal,
            inputs=[goal_proj_dd, goal_title_tb, goal_note_tb],
            outputs=[goal_msg, goal_title_tb, goal_note_tb],
        ).then(refresh_goals, inputs=[goal_proj_dd], outputs=GOAL_OUT)
        goal_tab.select(refresh_goals, inputs=[goal_proj_dd], outputs=GOAL_OUT)

        # ── 生成周报 ──
        def handle_report(ws_d, we_d):
            s = _s()
            try:
                report = generate_weekly_report(s, ws_d, we_d)
                return report.content, _make_report_msg_html(True, len(json.loads(report.task_ids)), is_plan=False)
            except ValueError as e: return "", f'<span style="color:red">❌ {e}</span>'
            except Exception as e: logger.exception("生成失败"); return "", f'<span style="color:red">❌ 失败: {e}</span>'
            finally: s.close()
        report_btn.click(handle_report, inputs=[ws_state, we_state], outputs=[report_out, report_msg])

        # ── 历史查询 ──
        def handle_history(ws_s, we_s, proj, status, kw):
            ws = _parse(ws_s) if ws_s else None; we = _parse(we_s) if we_s else None
            pid = _proj_id(proj) if proj else None; sv = status if status != "全部" else None
            kwv = kw.strip() if kw and kw.strip() else None
            s = _s()
            try: tasks = get_all_tasks(s, ws, we, pid, sv, kwv)
            finally: s.close()
            if not tasks: return '<div style="color:#888;padding:20px">没有匹配的任务</div>'
            from collections import defaultdict
            # 仅统计叶子任务工时，避免父子重复计算（父任务 hours = 子任务 hours 之和）
            parent_ids = {t.parent_id for t in tasks if t.parent_id is not None}
            def _leaf_hours(ts): return sum(t.hours or 0 for t in ts if t.id not in parent_ids)
            weeks = defaultdict(lambda: defaultdict(list))
            for t in tasks: weeks[f"{t.week_start} ~ {t.week_end}"][t.project.name].append(t)
            total = _leaf_hours(tasks)
            parts = [f'<div style="margin-bottom:8px">共 {len(tasks)} 条，总工时 {total:.1f}h</div>']
            for wk in sorted(weeks.keys(), reverse=True):
                pgs = weeks[wk]; wh = _leaf_hours([t for pp in pgs.values() for t in pp])
                wk_parts = []
                for pname, ptasks in pgs.items():
                    ph = _leaf_hours(ptasks)
                    rows = []
                    for t in ptasks:
                        tid = t.id
                        checked = 'checked' if t.status == 'completed' else ''
                        desc_raw = t.description
                        desc_escaped = desc_raw.replace("'", "\\'").replace('"', "&quot;")
                        desc_display = desc_escaped[:80] + ("…" if len(desc_raw) > 80 else "")
                        hours_str = f"{t.hours}h" if t.hours else "—"
                        rows.append(
                            f'<tr>'
                            f'<td width="24"><input type="checkbox" class="hist-cb" {checked} '
                            f'onchange="histToggleTask({tid}, this.checked)"></td>'
                            f'<td><span id="hname_task_{tid}" data-full="{desc_escaped}" '
                            f'style="cursor:text" ondblclick="histEditTask({tid})">{desc_display}</span></td>'
                            f'<td width="50" align="right">{hours_str}</td>'
                            f'<td width="28"><button onclick="histEditTask({tid})" '
                            f'style="background:none;border:none;cursor:pointer;font-size:13px;padding:0 4px" '
                            f'title="编辑描述">✏</button></td>'
                            f'</tr>'
                        )
                    wk_parts.append(f'<div style="margin-bottom:6px;border:1px solid #e0e0e0;border-radius:4px;overflow:hidden"><div style="background:#f9f9f9;padding:4px 8px;font-size:12px;font-weight:bold">📁 {pname} ({ph:.1f}h)</div><table width="100%" style="font-size:12px">{"".join(rows)}</table></div>')
                parts.append(f'<div style="margin-bottom:12px"><div style="font-weight:bold;margin-bottom:4px">📅 {wk} ({wh:.1f}h)</div>{"".join(wk_parts)}</div>')
            return "".join(parts)
        h_search_btn.click(handle_history, inputs=[h_ws_tb, h_we_tb, h_proj_dd, h_status_dd, h_kw_tb], outputs=[hist_html])

        # ── 导出 Markdown ──
        def _build_md_tree(lines, task, children_map, depth):
            """递归渲染任务节点为 Markdown 列表项（父任务粗体，子任务缩进）"""
            prefix = "  " * depth
            hours_str = f" ({task.hours}h)" if task.hours else ""
            desc = task.description.replace("[", "\\[").replace("]", "\\]")
            has_kids = task.id in children_map
            body = f"**{desc}**" if has_kids else desc
            lines.append(f"{prefix}- {body}{hours_str}")
            for child in sorted(children_map.get(task.id, []), key=lambda c: (c.sort_order, c.created_at or datetime.min)):
                _build_md_tree(lines, child, children_map, depth + 1)

        def handle_export(ws_s, we_s, proj, status, kw):
            """按当前查询条件导出 Markdown（父子结构保留）"""
            ws = _parse(ws_s) if ws_s else None; we = _parse(we_s) if we_s else None
            pid = _proj_id(proj) if proj else None; sv = status if status != "全部" else None
            kwv = kw.strip() if kw and kw.strip() else None
            s = _s()
            try:
                tasks = get_all_tasks(s, ws, we, pid, sv, kwv)
            finally:
                s.close()
            if not tasks:
                return "", '<span style="color:red">❌ 没有匹配的任务可导出</span>'

            from collections import defaultdict
            # 按周分组（倒序）
            weeks = defaultdict(list)
            for t in tasks:
                weeks[f"{t.week_start} ~ {t.week_end}"].append(t)

            lines = []
            for wk in sorted(weeks.keys(), reverse=True):
                lines.append(f"# 📅 {wk}")
                lines.append("")
                week_tasks = weeks[wk]
                # 按项目分组
                proj_groups = defaultdict(list)
                for t in week_tasks:
                    proj_groups[t.project.name].append(t)
                for pname in sorted(proj_groups.keys()):
                    lines.append(f"## 📁 {pname}")
                    lines.append("")
                    pts = proj_groups[pname]
                    all_ids = {t.id for t in pts}
                    # 根节点：parent_id 为 None 或父节点不在当前集合中
                    roots = [t for t in pts if t.parent_id is None or t.parent_id not in all_ids]
                    roots.sort(key=lambda t: (t.sort_order, t.created_at or datetime.min))
                    # 子节点映射
                    children_map = defaultdict(list)
                    for t in pts:
                        if t.parent_id is not None:
                            children_map[t.parent_id].append(t)
                    for root in roots:
                        _build_md_tree(lines, root, children_map, 0)
                    lines.append("")

            md_text = "\n".join(lines)
            # 通过 toast HTML 中的 img onload 自动复制（绕过 Gradio JS 链的参数传递问题）。
            # 关键：toast HTML 每次必须不同 —— 若两次返回完全相同的字符串，Gradio 会复用
            # 已有 DOM，img 不重新加载，onload 不触发，表现为"第二次导出失效"。
            # data-nonce 用时间戳保证字符串唯一，强制前端重建 img 节点。
            nonce = datetime.now().timestamp()
            toast_html = (
                '<img src="data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7"'
                f' data-nonce="{nonce}" style="display:none"'
                ' onload="var ta=document.querySelector(\'#export-md-box textarea\');'
                'if(!ta||!ta.value)return;var t=ta.value;'
                'var fb=function(){var x=document.createElement(\'textarea\');x.value=t;'
                'x.style.position=\'fixed\';x.style.left=\'-9999px\';document.body.appendChild(x);'
                'x.select();try{document.execCommand(\'copy\');}catch(e){}'
                'document.body.removeChild(x);};'
                'if(navigator.clipboard&&navigator.clipboard.writeText){'
                'navigator.clipboard.writeText(t).catch(fb);}else{fb();}">'
                '<span style="color:#2e7d32">✅ 已复制到剪贴板</span>'
            )
            return md_text, toast_html

        export_btn.click(
            fn=handle_export,
            inputs=[h_ws_tb, h_we_tb, h_proj_dd, h_status_dd, h_kw_tb],
            outputs=[export_md_box, export_toast],
        )

        # ── 设置页面 ──
        def handle_create_project(name):
            if not name or not name.strip(): return ("❌ 名称不能为空", *refresh_proj_ui())
            s = _s()
            try: create_project(s, name.strip()); msg = f"✅ 项目「{name.strip()}」已创建"
            except ValueError as e: msg = f"❌ {e}"
            finally: s.close()
            return (msg, *refresh_proj_ui())
        create_proj_btn.click(handle_create_project, inputs=[new_proj_tb], outputs=[proj_msg, proj_table_html, rename_proj_dd, del_proj_dd]).then(refresh_tree, inputs=FULL_IN, outputs=TREE_OUT).then(refresh_goals, inputs=[goal_proj_dd], outputs=GOAL_OUT)

        def handle_rename_project(old, new):
            if not old: return ("❌ 请选择项目", *refresh_proj_ui())
            if not new or not new.strip(): return ("❌ 新名称不能为空", *refresh_proj_ui())
            pid = _proj_id(old)
            if not pid: return ("❌ 项目不存在", *refresh_proj_ui())
            s = _s()
            try: update_project(s, pid, new.strip()); msg = f"✅ 已重命名为「{new.strip()}」"
            except ValueError as e: msg = f"❌ {e}"
            finally: s.close()
            return (msg, *refresh_proj_ui())
        rename_proj_btn.click(handle_rename_project, inputs=[rename_proj_dd, rename_proj_tb], outputs=[proj_msg, proj_table_html, rename_proj_dd, del_proj_dd]).then(refresh_tree, inputs=FULL_IN, outputs=TREE_OUT).then(refresh_goals, inputs=[goal_proj_dd], outputs=GOAL_OUT)

        def handle_delete_project(name):
            if not name: return ("❌ 请选择项目", *refresh_proj_ui())
            pid = _proj_id(name)
            if not pid: return ("❌ 项目不存在", *refresh_proj_ui())
            s = _s()
            try: r = delete_project(s, pid); msg = f"✅ 已删除「{name}」（{r['tasks']} 任务, {r['plans']} 计划, {r['goals']} 目标）"
            except ValueError as e: msg = f"❌ {e}"
            finally: s.close()
            return (msg, *refresh_proj_ui())
        del_proj_btn.click(handle_delete_project, inputs=[del_proj_dd], outputs=[proj_msg, proj_table_html, rename_proj_dd, del_proj_dd]).then(refresh_tree, inputs=FULL_IN, outputs=TREE_OUT).then(refresh_goals, inputs=[goal_proj_dd], outputs=GOAL_OUT)

        def handle_save_settings(hours):
            s = _s()
            try:
                r = s.query(Setting).filter(Setting.key == "total_hours_per_week").first()
                if r: r.value = str(hours); r.updated_at = datetime.now()
                else: s.add(Setting(key="total_hours_per_week", value=str(hours)))
                s.commit(); return f"✅ 已保存：默认 {hours}h/周"
            finally: s.close()
        save_set_btn.click(handle_save_settings, inputs=[default_h_num], outputs=[set_msg]).then(refresh_tree, inputs=FULL_IN, outputs=TREE_OUT)

        app.load(lambda: refresh_proj_ui(), outputs=[proj_table_html, rename_proj_dd, del_proj_dd])
        app.load(refresh_goals, inputs=[goal_proj_dd], outputs=GOAL_OUT)
        app.load(lambda: refresh_tree(dws, dwe, dpws, dpwe, None, "current"), outputs=TREE_OUT)

    return app


def main():
    build_app().launch(server_name="127.0.0.1", server_port=7860, share=False, inbrowser=True)


if __name__ == "__main__":
    main()
