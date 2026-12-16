/* 编辑历史：文档快照栈 + 连续同类操作 0.8s 合并（Editroom EditorModel.swift:195-200 / 988-1033）。
 *
 * 只保存可编辑文档集（V01 + 4 个事件文件）的快照，不保存整个项目；
 * undo 时把快照通过 restore 命令写回，而不是回滚数据目录。
 */

export const HISTORY_LIMIT = 200;
export const COALESCE_MS = 800;

export class History {
  constructor({ limit = HISTORY_LIMIT, coalesceMs = COALESCE_MS } = {}) {
    this.limit = limit;
    this.coalesceMs = coalesceMs;
    this.entries = [];
    this.index = -1;
    this.lastKey = null;
    this.lastAt = 0;
  }

  /** 用当前文档重置（打开项目 / 重新载入后调用）。 */
  reset(snapshot) {
    this.entries = [snapshot];
    this.index = 0;
    this.lastKey = null;
    this.lastAt = 0;
  }

  /**
   * 提交一步之后的文档快照。
   * @returns {boolean} 是否真的新增了一步（被合并时返回 false）
   */
  push(snapshot, key = null, now = Date.now()) {
    if (this.index < 0) {
      this.reset(snapshot);
      return true;
    }
    const merged = Boolean(key) && key === this.lastKey && now - this.lastAt <= this.coalesceMs;
    this.lastKey = key;
    this.lastAt = now;
    if (merged && this.index > 0) {
      // 同一串连续操作（连续点方向键改同一个边）只保留 burst 之前的那一步。
      return false;
    }
    this.entries = this.entries.slice(0, this.index + 1);
    this.entries.push(snapshot);
    if (this.entries.length > this.limit + 1) this.entries.shift();
    this.index = this.entries.length - 1;
    return true;
  }

  canUndo() {
    return this.index > 0;
  }

  canRedo() {
    return this.index >= 0 && this.index < this.entries.length - 1;
  }

  undo() {
    if (!this.canUndo()) return null;
    this.index -= 1;
    this.lastKey = null;
    this.lastAt = 0;
    return this.entries[this.index];
  }

  redo() {
    if (!this.canRedo()) return null;
    this.index += 1;
    this.lastKey = null;
    this.lastAt = 0;
    return this.entries[this.index];
  }

  /** 当前步骤的快照（用于展示/调试）。 */
  current() {
    return this.index >= 0 ? this.entries[this.index] : null;
  }

  get size() {
    return this.entries.length;
  }
}
