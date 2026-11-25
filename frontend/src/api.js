// 后端接口封装：统一拼 /api 前缀、统一错误提取
// 注意：图书列表关键词参数是 keyword；借阅记录列表关键词参数是 q（两者暂不统一）

const BASE = '/api'

export class ApiError extends Error {
  constructor(message, status = 0, isNetwork = false) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.isNetwork = isNetwork
  }
}

function buildQuery(params) {
  const search = new URLSearchParams()
  Object.entries(params || {}).forEach(([key, value]) => {
    if (value === undefined || value === null) return
    if (String(value).trim() === '') return
    search.append(key, value)
  })
  const text = search.toString()
  return text ? `?${text}` : ''
}

async function request(path, { method = 'GET', body, params } = {}) {
  let response
  try {
    response = await fetch(`${BASE}${path}${buildQuery(params)}`, {
      method,
      headers: body ? { 'Content-Type': 'application/json' } : undefined,
      body: body ? JSON.stringify(body) : undefined,
    })
  } catch {
    // fetch 抛错说明连不上后端（对应验收 4.6「后端未启动应给出提示」）
    throw new ApiError('无法连接服务，请确认后端已在 127.0.0.1:8000 启动', 0, true)
  }

  if (response.status === 204) return null

  const data = await response.json().catch(() => null)

  if (!response.ok) {
    const detail = data && data.detail
    const message =
      typeof detail === 'string' ? detail : `请求失败（HTTP ${response.status}）`
    throw new ApiError(message, response.status)
  }

  return data
}

export const api = {
  // 图书：参数用 keyword
  listBooks: (params) => request('/books', { params }),
  createBook: (payload) => request('/books', { method: 'POST', body: payload }),
  updateBook: (id, payload) =>
    request(`/books/${id}`, { method: 'PUT', body: payload }),
  deleteBook: (id) => request(`/books/${id}`, { method: 'DELETE' }),
  listCategories: () => request('/books/categories'),

  // 借还：按图书 id 调用
  borrowBook: (bookId, borrower) =>
    request(`/books/${bookId}/borrow`, { method: 'POST', body: { borrower } }),
  returnBook: (bookId) => request(`/books/${bookId}/return`, { method: 'POST' }),

  // 借阅记录：参数用 q
  listBorrows: (params) => request('/borrows', { params }),

  // 统计
  getStats: () => request('/stats'),
  getPopular: (limit = 5) => request('/stats/popular', { params: { limit } }),
  health: () => request('/health'),
}
