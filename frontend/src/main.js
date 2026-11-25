import './style.css'
import { api } from './api.js'

// ---------- 状态 ----------
const state = {
  filters: { keyword: '', category: '', status: '' }, // 图书列表筛选
  recordStatus: 'active', // 借阅记录标签页：active / returned / overdue
  categories: [],
  books: [],
  records: [],
  stats: { total_copies: 0, borrowed_copies: 0, available_copies: 0, overdue_records: 0 },
  popular: [],
  editingId: null, // 编辑中的图书 id，null 表示新增
  borrowingBook: null, // 借出弹窗对应的图书
}

// ---------- DOM ----------
const $ = (selector) => document.querySelector(selector)
const els = {
  toast: $('#toast'),
  statTotal: $('#stat-total'),
  statBorrowed: $('#stat-borrowed'),
  statAvailable: $('#stat-available'),
  statOverdue: $('#stat-overdue'),
  popularList: $('#popular-list'),
  popularEmpty: $('#popular-empty'),
  searchInput: $('#search-input'),
  categorySelect: $('#category-select'),
  statusSelect: $('#status-select'),
  resetBtn: $('#reset-btn'),
  addBookBtn: $('#add-book-btn'),
  booksBody: $('#books-body'),
  booksEmpty: $('#books-empty'),
  booksCount: $('#books-count'),
  recordTabs: $('#record-tabs'),
  recordsBody: $('#records-body'),
  recordsEmpty: $('#records-empty'),
  bookDialog: $('#book-dialog'),
  bookDialogTitle: $('#book-dialog-title'),
  bookForm: $('#book-form'),
  borrowDialog: $('#borrow-dialog'),
  borrowForm: $('#borrow-form'),
  borrowBookTitle: $('#borrow-book-title'),
}

// ---------- 工具 ----------
function escapeHtml(value) {
  return String(value ?? '').replace(
    /[&<>"']/g,
    (ch) =>
      ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[ch]
  )
}

let toastTimer = null
function showToast(message, type = 'info') {
  els.toast.textContent = message
  els.toast.className = `toast ${type}`
  els.toast.hidden = false
  clearTimeout(toastTimer)
  toastTimer = setTimeout(() => {
    els.toast.hidden = true
  }, 3000)
}

function bookBadgeClass(status) {
  if (status === '在架') return 'badge ok'
  if (status === '借出') return 'badge out'
  return 'badge late'
}

function recordBadgeClass(status) {
  if (status === '在借') return 'badge out'
  if (status === '逾期') return 'badge late'
  if (status === '逾期归还') return 'badge warn'
  return 'badge ok'
}

// 统一执行写操作：失败只提示、不动现有数据；成功则提示 + 全量刷新
async function runWrite(action, successMessage) {
  try {
    await action()
    showToast(successMessage, 'success')
    await refreshAll()
    return true
  } catch (error) {
    showToast(error.message || '操作失败', 'error')
    return false
  }
}

// ---------- 数据加载 ----------
async function loadBooks() {
  // 图书列表关键词参数：keyword（不是 q）
  const data = await api.listBooks({
    keyword: state.filters.keyword,
    category: state.filters.category,
    status: state.filters.status,
  })
  state.books = data.items
  renderBooks()
}

async function loadRecords() {
  // 借阅记录列表关键词参数：q
  const data = await api.listBorrows({ status: state.recordStatus })
  state.records = data.items
  renderRecords()
}

async function loadStats() {
  const [stats, popular] = await Promise.all([api.getStats(), api.getPopular(5)])
  state.stats = stats
  state.popular = popular.items
  renderStats()
}

async function loadCategories() {
  const data = await api.listCategories()
  state.categories = data.items
  renderCategories()
}

async function refreshAll() {
  await Promise.all([loadBooks(), loadRecords(), loadStats()])
}

// ---------- 渲染 ----------
function renderStats() {
  // 看板为册级口径（总册数 / 在借 / 可借 / 逾期记录），与图书列表的行数不是同一口径
  els.statTotal.textContent = state.stats.total_copies
  els.statBorrowed.textContent = state.stats.borrowed_copies
  els.statAvailable.textContent = state.stats.available_copies
  els.statOverdue.textContent = state.stats.overdue_records

  if (state.popular.length === 0) {
    els.popularList.innerHTML = ''
    els.popularEmpty.hidden = false
    return
  }
  els.popularEmpty.hidden = true
  els.popularList.innerHTML = state.popular
    .map(
      (item, index) =>
        `<li><span class="rank">${index + 1}</span>${escapeHtml(item.title)}<em>${item.borrow_count} 次</em></li>`
    )
    .join('')
}

function renderCategories() {
  const current = els.categorySelect.value
  els.categorySelect.innerHTML =
    '<option value="">全部分类</option>' +
    state.categories
      .map((name) => `<option value="${escapeHtml(name)}">${escapeHtml(name)}</option>`)
      .join('')
  if (state.categories.includes(current)) {
    els.categorySelect.value = current
  }
}

function renderBooks() {
  els.booksCount.textContent = `共 ${state.books.length} 种`

  if (state.books.length === 0) {
    els.booksBody.innerHTML = ''
    els.booksEmpty.hidden = false
    return
  }
  els.booksEmpty.hidden = true

  els.booksBody.innerHTML = state.books
    .map((book) => {
      const canBorrow = book.available_copies > 0
      return `
        <tr>
          <td>${escapeHtml(book.title)}</td>
          <td>${escapeHtml(book.author)}</td>
          <td class="mono">${escapeHtml(book.isbn)}</td>
          <td>${escapeHtml(book.category)}</td>
          <td>${book.available_copies} / ${book.total_copies}</td>
          <td><span class="${bookBadgeClass(book.status)}">${escapeHtml(book.status)}</span></td>
          <td class="actions">
            <button class="btn small" type="button" data-action="borrow" data-id="${book.id}"
              ${canBorrow ? '' : 'disabled'}>借出</button>
            <button class="btn small ghost" type="button" data-action="edit" data-id="${book.id}">编辑</button>
            <button class="btn small danger" type="button" data-action="delete" data-id="${book.id}">删除</button>
          </td>
        </tr>`
    })
    .join('')
}

function renderRecords() {
  if (state.records.length === 0) {
    els.recordsBody.innerHTML = ''
    els.recordsEmpty.hidden = false
    return
  }
  els.recordsEmpty.hidden = true

  els.recordsBody.innerHTML = state.records
    .map((record) => {
      const canReturn = record.return_date === null
      return `
        <tr>
          <td>${escapeHtml(record.borrower)}</td>
          <td>${escapeHtml(record.title)}</td>
          <td class="mono">${escapeHtml(record.borrow_date)}</td>
          <td class="mono">${escapeHtml(record.due_date)}</td>
          <td><span class="${recordBadgeClass(record.status)}">${escapeHtml(record.status)}</span></td>
          <td>${record.overdue_days > 0 ? `${record.overdue_days} 天` : '—'}</td>
          <td class="actions">
            <button class="btn small" type="button" data-action="return"
              data-book-id="${record.book_id}" ${canReturn ? '' : 'disabled'}>归还</button>
          </td>
        </tr>`
    })
    .join('')
}

// ---------- 弹窗 ----------
function openBookDialog(book) {
  state.editingId = book ? book.id : null
  els.bookDialogTitle.textContent = book ? '编辑图书' : '添加图书'
  els.bookForm.reset()
  els.bookForm.elements.total_copies.value = '1'
  if (book) {
    els.bookForm.elements.title.value = book.title
    els.bookForm.elements.author.value = book.author
    els.bookForm.elements.isbn.value = book.isbn
    els.bookForm.elements.category.value = book.category
    els.bookForm.elements.total_copies.value = book.total_copies
  }
  els.bookDialog.showModal()
}

function openBorrowDialog(book) {
  state.borrowingBook = book
  els.borrowBookTitle.textContent = book.title
  els.borrowForm.reset()
  els.borrowDialog.showModal()
}

// ---------- 事件 ----------
let searchTimer = null
els.searchInput.addEventListener('input', () => {
  clearTimeout(searchTimer)
  searchTimer = setTimeout(async () => {
    state.filters.keyword = els.searchInput.value.trim()
    try {
      await loadBooks()
    } catch (error) {
      showToast(error.message, 'error')
    }
  }, 300)
})

els.categorySelect.addEventListener('change', async () => {
  state.filters.category = els.categorySelect.value
  try {
    await loadBooks()
  } catch (error) {
    showToast(error.message, 'error')
  }
})

els.statusSelect.addEventListener('change', async () => {
  state.filters.status = els.statusSelect.value
  try {
    await loadBooks()
  } catch (error) {
    showToast(error.message, 'error')
  }
})

els.resetBtn.addEventListener('click', async () => {
  state.filters = { keyword: '', category: '', status: '' }
  els.searchInput.value = ''
  els.categorySelect.value = ''
  els.statusSelect.value = ''
  try {
    await loadBooks()
  } catch (error) {
    showToast(error.message, 'error')
  }
})

els.addBookBtn.addEventListener('click', () => openBookDialog(null))

// 图书列表：事件委托，处理借出 / 编辑 / 删除
els.booksBody.addEventListener('click', async (event) => {
  const button = event.target.closest('button[data-action]')
  if (!button) return

  const id = Number(button.dataset.id)
  const book = state.books.find((item) => item.id === id)
  if (!book) return

  if (button.dataset.action === 'borrow') {
    openBorrowDialog(book)
    return
  }

  if (button.dataset.action === 'edit') {
    openBookDialog(book)
    return
  }

  if (button.dataset.action === 'delete') {
    if (!window.confirm(`确定删除《${book.title}》吗？此操作不可撤销。`)) return
    await runWrite(() => api.deleteBook(id), '删除成功')
  }
})

// 借阅记录：归还（按 book_id 调用）
els.recordsBody.addEventListener('click', async (event) => {
  const button = event.target.closest('button[data-action="return"]')
  if (!button) return
  const bookId = Number(button.dataset.bookId)
  if (!window.confirm('确认归还这本书吗？')) return
  await runWrite(() => api.returnBook(bookId), '归还成功')
})

// 标签页切换
els.recordTabs.addEventListener('click', async (event) => {
  const tab = event.target.closest('button[data-status]')
  if (!tab) return
  state.recordStatus = tab.dataset.status
  els.recordTabs
    .querySelectorAll('.tab')
    .forEach((item) => item.classList.toggle('active', item === tab))
  try {
    await loadRecords()
  } catch (error) {
    showToast(error.message, 'error')
  }
})

// 弹窗取消按钮
document.querySelectorAll('[data-close]').forEach((button) => {
  button.addEventListener('click', () => button.closest('dialog').close())
})

// 新增 / 编辑保存
els.bookForm.addEventListener('submit', async (event) => {
  event.preventDefault()
  const form = els.bookForm
  const payload = {
    title: form.elements.title.value.trim(),
    author: form.elements.author.value.trim(),
    isbn: form.elements.isbn.value.trim(),
    category: form.elements.category.value.trim(),
    total_copies: Number(form.elements.total_copies.value),
  }

  const isEdit = state.editingId !== null
  const ok = await runWrite(
    () => (isEdit ? api.updateBook(state.editingId, payload) : api.createBook(payload)),
    isEdit ? '保存成功' : '图书已添加'
  )
  if (!ok) return

  els.bookDialog.close()
  form.reset()
  // 新增可能带来新分类，刷新下拉
  try {
    await loadCategories()
  } catch (error) {
    showToast(error.message, 'error')
  }
})

// 借出提交
els.borrowForm.addEventListener('submit', async (event) => {
  event.preventDefault()
  if (!state.borrowingBook) return
  const borrower = els.borrowForm.elements.borrower.value.trim()

  const ok = await runWrite(
    () => api.borrowBook(state.borrowingBook.id, borrower),
    '借出成功'
  )
  if (!ok) return
  els.borrowDialog.close()
  els.borrowForm.reset()
})

// ---------- 启动 ----------
async function bootstrap() {
  try {
    await api.health()
    await loadCategories()
    await refreshAll()
  } catch (error) {
    showToast(error.message, 'error')
  }
}

bootstrap()
