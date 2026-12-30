'use strict'

// Appearance. This runs before the body paints, so the page never flashes the wrong theme.
const root = document.documentElement
const store = {
  get(key, area = 'localStorage') {
    try {
      return window[area].getItem(key)
    } catch {
      return null
    }
  },
  set(key, value, area = 'localStorage') {
    try {
      window[area].setItem(key, value)
    } catch {}
  },
}
function applyLook() {
  const dark = store.get('summer.theme') !== 'light'
  const large = store.get('summer.largeText') === 'true'
  root.dataset.theme = dark ? 'dark' : 'light'
  root.dataset.size = large ? 'large' : 'normal'
  for (const [id, on, off, label] of [
    ['theme', dark, 'Switch to dark mode', 'Switch to light mode'],
    ['typeSize', large, 'Use larger text', 'Use standard text'],
  ]) {
    const control = document.getElementById(id)
    control?.setAttribute('aria-pressed', String(on))
    if (control) control.title = on ? label : off
  }
}
applyLook()
window.addEventListener('storage', applyLook)

// DOM helpers
const $ = (id) => document.getElementById(id)
function el(tag, cls = '', ...children) {
  const node = document.createElement(tag)
  if (cls) node.className = cls
  node.append(...children.filter((c) => c !== false && c != null && c !== ''))
  return node
}
const box = (cls, ...children) => el('div', cls, ...children)
function btn(text, fn, cls = 'action') {
  const node = el('button', cls, text)
  node.type = 'button'
  node.onclick = fn
  return node
}
function link(text, href, cls = '') {
  const node = el('a', cls, text)
  node.href = href
  return node
}
const paths = {
  search: 'M21 21l-5-5M18 10a8 8 0 1 1-16 0 8 8 0 0 1 16 0',
  spark: 'M10 3Q10 12 2 13Q10 14 10 22Q11 14 19 13Q11 12 10 3ZM19 2v6M16 5h6',
  deep: 'M12 3v18M5 3v3q0 6 7 6M19 3v3q0 6-7 6',
  close: 'M5 5l14 14M19 5 5 19',
  chevron: 'm9 6 6 6-6 6',
  auto: 'm12 3 9 5-9 5-9-5zM3 13l9 5 9-5',
  projects: 'M3 5h7l2 3h9v12H3z',
  code: 'M8 6l-6 6 6 6M16 6l6 6-6 6',
  docs: 'M5 3h9l5 5v13H5zM14 3v5h5M9 13h6m-6 4h6',
  config: 'm12 2 9 5v10l-9 5-9-5V7zM3 7l9 5 9-5m-9 5v10',
  history: 'M2 12h6m8 0h6M16 12a4 4 0 1 1-8 0 4 4 0 1 1 8 0',
  people: 'M16 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0M4 21q0-7 8-7t8 7',
  recent: 'M12 7v5l3 2M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0',
  Robotics: 'M4 8h16v12H4zM12 4v4M8 13v2m8-2v2M1 12v5m22-5v5M10 4h4',
  Autonomy: 'M3 10 21 3l-7 18-3-8z',
  Perception: 'M2 12Q12-3 22 12Q12 27 2 12ZM16 12a4 4 0 1 1-8 0 4 4 0 1 1 8 0',
  'Machine learning':
    'm5 6 14 12M5 18 19 6M5 6v12M19 6v12M8 6a3 3 0 1 1-6 0 3 3 0 1 1 6 0M22 6a3 3 0 1 1-6 0 3 3 0 1 1 6 0M8 18a3 3 0 1 1-6 0 3 3 0 1 1 6 0M22 18a3 3 0 1 1-6 0 3 3 0 1 1 6 0',
  Simulation: 'm12 2 9 5v10l-9 5-9-5V7zM3 7l9 5 9-5m-9 5v10',
  Infrastructure: 'M3 4h18v6H3zM3 14h18v6H3zM6 7h1m-1 10h1',
  'Aerial systems': 'm2 14 8-5 1-6h2l1 6 8 5v2l-8-2-1 5 2 2H9l2-2-1-5-8 2Z',
  Other: 'M3 5h7l2 3h9v12H3zM3 11h18',
}
function icon(name) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg')
  svg.setAttribute('viewBox', '0 0 24 24')
  svg.setAttribute('aria-hidden', 'true')
  svg.innerHTML = `<path d="${paths[name] || paths.Other}" stroke="currentColor" fill="none" stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round"/>`
  return svg
}

// Index data
let entries = [],
  byId = new Map(),
  copies = new Map(),
  labels = {},
  counts = {},
  stamp,
  ready
const modes = {
  auto: 'All sources',
  projects: 'Projects',
  code: 'Code',
  docs: 'Docs',
  config: 'Dependencies',
  history: 'Commits',
  people: 'Contributors',
}
const tabs = { '': 'Overview', files: 'Files', commits: 'Commits', people: 'Contributors' }
const orders = {
  recent: ['Recent activity', (a, b) => b.updated.localeCompare(a.updated)],
  name: ['Name', (a, b) => a.title.localeCompare(b.title)],
  files: ['Most files', (a, b) => b.files - a.files],
}
const team = (e) => ['original', 'fork'].includes(e.label)

async function checked(res) {
  if (res.status === 409) throw Error('The index was just refreshed. Reload the page to see the new version.')
  if (res.ok) return res
  const body = await res.json().catch(() => ({}))
  throw Error(body.error || 'Could not load this. Please try again.')
}
async function send(path, data) {
  const options = data && {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ...data, stamp }),
  }
  return (await checked(await fetch('/' + path, options))).json()
}
// Posts a question and passes each server-sent event to handle(name, data) as it arrives.
// A server that answers with plain JSON instead has that returned.
async function stream(path, query, signal, handle) {
  await ready
  const res = await checked(
    await fetch('/' + path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
      body: JSON.stringify({ ...query, stamp, stream: true }),
      signal,
    }),
  )
  if (!res.headers.get('content-type')?.includes('text/event-stream') || !res.body) return res.json()
  const read = (frame) => {
    let name = 'message'
    const lines = []
    for (const line of frame.split(/\r?\n/)) {
      if (line.startsWith('event:')) name = line.slice(6).trim()
      else if (line.startsWith('data:')) lines.push(line.slice(5).trim())
    }
    if (lines.length) handle(name, JSON.parse(lines.join('\n')))
  }
  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buf = ''
  for (let done = false; !done; ) {
    const part = await reader.read()
    done = part.done
    buf += decoder.decode(part.value || new Uint8Array(), { stream: !done })
    const frames = buf.split(/\r?\n\r?\n/)
    buf = frames.pop()
    frames.forEach(read)
  }
  if (buf.trim()) read(buf)
}
// Answers from the server are kept until the page is reloaded, so going back is immediate.
const cache = new Map()
async function api(path, data) {
  await ready
  const key = path + JSON.stringify(data)
  if (!cache.has(key)) {
    const request = send(path, data)
    cache.set(key, request)
    request.catch(() => cache.delete(key))
  }
  return cache.get(key)
}

function groupBy(list, key) {
  const groups = new Map()
  for (const item of list) {
    const k = key(item)
    if (groups.has(k)) groups.get(k).push(item)
    else groups.set(k, [item])
  }
  return groups
}
const withoutRefs = (text) => text.replace(/\s*\[\d+\]/g, '')
const clip = (text, n) => (text.length > n ? text.slice(0, n).replace(/\s+\S*$/, '') + '…' : text)
function describe(e) {
  if (e.summary) return withoutRefs(e.summary)
  if (!e.readme)
    return e.files ? 'No README. Browse its files and commits.' : 'No readable files at this revision.'
  return clip(
    e.preview
      .replace(/<[^>]*>|!?\[([^\]]*)\]\([^)]*\)|[#*`]/g, '$1 ')
      .replace(/\s+/g, ' ')
      .trim(),
    200,
  )
}
// Checkouts named "repo" or "src" say nothing, so use the Git origin or the parent folder instead.
function titleOf(e) {
  if (!/^(repo|src|code|project|workspace)$/i.test(e.name)) return e.name
  return e.origin.split('/')[1] || e.root.split('/').at(-2)
}
let ui = {
  name: 'Summer',
  team: '',
  headline: 'Explore local projects',
  footer: 'Runs locally with Gemma 4',
  assistant: 'Gemma',
  examples: ['How do I run tests?', 'Recent commits', 'What changed this month?'],
  prefixes: [],
  research: false,
}
const teamHeading = () => (ui.team ? 'Built by ' + ui.team : 'Team projects')
const upstreamNote = () =>
  ui.team ? 'Includes upstream authors, who may not be ' + ui.team + ' members.' : 'Includes upstream authors.'
function stripRoot(path) {
  for (const prefix of ui.prefixes || []) {
    if (path.startsWith(prefix)) return path.slice(prefix.length).split('/').filter(Boolean)
  }
  return path.replace(/^\/+/, '').split('/').filter(Boolean)
}
function applyBrand() {
  const brand = $('brandName')
  if (brand) brand.textContent = (ui.name || 'Summer').toUpperCase()
  const h1 = $('hero')?.querySelector('h1')
  if (h1) h1.textContent = ui.headline || 'Explore local projects'
  const footBrand = $('footBrand')
  if (footBrand) footBrand.textContent = ui.footer || ''
  const askLabel = $('askLabel')
  if (askLabel) askLabel.textContent = 'Ask ' + (ui.assistant || 'Gemma')
}
function adopt(data) {
  ;({ stamp, labels, counts } = data)
  if (data.ui) ui = { ...ui, ...data.ui }
  applyBrand()
  entries = data.entries.map((e) => {
    const where = stripRoot(e.root)
    const title = titleOf(e)
    // The folder a project sits in. The last part is dropped when it only repeats the title.
    const folder = (where.at(-1) === title ? where.slice(0, -1) : where).join('/')
    return {
      ...e,
      title,
      folder,
      about: describe(e),
      place: where.join('/'),
      space: (where[0] || '').toLowerCase(),
    }
  })
  byId = new Map(entries.map((e) => [e.id, e]))
  copies = groupBy(entries, sameProject)
}
const sameProject = (e) => e.title.toLowerCase()
const copiesOf = (e) => copies.get(sameProject(e))
function tally(list, values) {
  const found = new Map()
  for (const e of list)
    for (const v of values(e)) found.set(v, (found.get(v) || new Set()).add(e.title.toLowerCase()))
  return [...found].map(([v, set]) => [v, set.size]).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
}
const fmt = (n) => n.toLocaleString('en-US')
const plural = (n, one, many = one + 's') => fmt(n) + ' ' + (n === 1 ? one : many)
function when(day, style) {
  if (!day) return 'No history'
  const date = new Date(day + 'T12:00:00')
  const thisYear = date.getFullYear() === new Date().getFullYear()
  const short = thisYear ? { month: 'short', day: 'numeric' } : { month: 'short', year: 'numeric' }
  const long = {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    ...(style === 'day' && { weekday: 'short' }),
  }
  return date.toLocaleDateString('en-US', style ? long : short)
}
function dateTag(day) {
  const node = el('time', 'when', when(day))
  if (day) node.dateTime = day
  node.title = when(day, 'full')
  return node
}

// Routing. Everything needed to rebuild a view is in the URL hash, so views can be shared.
let page = 'home',
  params = new URLSearchParams(),
  project,
  tab = '',
  view = 0
function to(path, values = {}) {
  const query = new URLSearchParams(Object.entries(values).filter(([, v]) => v)).toString()
  return '#' + path + (query ? '?' + query : '')
}
const wikiLink = (e, tab = '', values) => to('wiki/' + e.uid + (tab && '/' + tab), values)
const fileLink = (e, path, line) => wikiLink(e, 'files', { path, line })
function go(href) {
  if (location.hash === href) render()
  else location.hash = href
}
// The current search with some values changed.
function refine(change) {
  const next = { ...Object.fromEntries(params), ask: '', ...change }
  if (next.mode === 'auto') next.mode = ''
  if (next.q || (next.mode && next.mode !== 'projects')) next.sort = next.missing = next.space = ''
  if (next.project) next.category = next.domain = next.tool = ''
  return to('projects', next)
}
const listing = () => !params.get('q') && ['', 'projects'].includes(params.get('mode') || '')

// Each history entry remembers its scroll position.
history.scrollRestoration = 'manual'
const visits = new Map()
let visit
let leaving = false // Set when a search is submitted, so focus moves on to the results.
function enter() {
  const last = visit
  if (last) last.y = window.scrollY
  let id = history.state?.visit
  if (!id) history.replaceState({ visit: (id = Date.now() + '-' + Math.random()) }, '')
  visit = visits.get(id)
  if (!visit || visit === last) visits.set(id, (visit = { y: 0 }))
}

// Highlighting
const common = new Set(
  'a an the of to in on is are was were do does did how what which who where when why and or for with from by this that has have anyone project projects show me find use uses using worked month'.split(
    ' ',
  ),
)
const terms = () => [
  ...new Set(
    ((params.get('q') || '').toLowerCase().match(/[\p{L}\p{N}_]+/gu) || []).filter(
      (w) => w.length > 1 && !common.has(w),
    ),
  ),
]
function marked(text, words = terms()) {
  const out = document.createDocumentFragment()
  if (!words.length) return out.append(text), out
  const longest = [...words].sort((a, b) => b.length - a.length).join('|')
  text
    .split(new RegExp('(?<![\\p{L}\\p{N}])(' + longest + ')', 'giu'))
    .forEach((part, i) => out.append(i % 2 ? el('mark', '', part) : part))
  return out
}
const keywords =
  /^(and|as|async|auto|await|bool|break|case|catch|class|const|continue|def|del|do|elif|else|enum|except|export|extends|false|False|final|finally|float|fn|for|from|func|function|if|impl|import|in|include|int|interface|is|lambda|let|mut|namespace|new|None|not|null|nullptr|or|override|pass|private|protected|pub|public|raise|return|self|static|std|string|struct|super|switch|template|this|throw|true|True|try|type|typename|unsigned|use|using|var|virtual|void|while|with|yield)$/
const slashComments =
  /\.(c|cc|cpp|cxx|h|hh|hpp|hxx|cu|cuh|js|jsx|ts|tsx|java|go|rs|swift|cs|kt|dart|proto|scala)$/i
// A light tokenizer: comments, strings, numbers and keywords. Returns one list of tokens per line.
function tokens(text, path) {
  const comment = slashComments.test(path) ? '\\/\\/[^\\n]*|\\/\\*[\\s\\S]*?\\*\\/' : '#[^\\n]*'
  const exp = new RegExp(
    `(${comment})|("""[\\s\\S]*?(?:"""|$)|'''[\\s\\S]*?(?:'''|$)|"(?:\\\\.|[^"\\\\\\n])*"|'(?:\\\\.|[^'\\\\\\n])*')|(\\b\\d[\\w.]*)|([A-Za-z_]\\w*)`,
    'g',
  )
  const lines = [[]]
  const push = (cls, value) =>
    value.split('\n').forEach((part, i) => {
      if (i) lines.push([])
      if (part) lines.at(-1).push([cls, part])
    })
  let at = 0
  for (const m of text.matchAll(exp)) {
    const cls = m[1] ? 'c' : m[2] ? 's' : m[3] ? 'n' : keywords.test(m[4]) ? 'k' : ''
    if (!cls) continue
    push('', text.slice(at, m.index))
    push(cls, m[0])
    at = m.index + m[0].length
  }
  push('', text.slice(at))
  return lines
}
function codeBlock(text, { path = '', start = 0, from = 0, to: end, hit = -1, words = [] } = {}) {
  const lines = tokens(text, path)
  const pre = el('pre', 'code' + (start ? '' : ' plain'))
  pre.tabIndex = 0
  pre.setAttribute('aria-label', 'Source code')
  pre.style.setProperty('--digits', String(start + lines.length).length)
  lines.slice(from, end).forEach((parts, i) => {
    const row = el('span', from + i === hit ? 'line hit' : 'line')
    if (start) row.dataset.n = start + from + i
    for (const [cls, part] of parts) {
      const value = words.length ? marked(part, words) : part
      row.append(cls ? el('i', cls, value) : value)
    }
    row.append('\n')
    pre.append(row)
  })
  return pre
}

// Markdown, built as DOM nodes so nothing in a repository can inject markup.
const isMarkdown = (path) => /\.mdx?$/i.test(path)
const isProse = (path) => /\.(rst|txt|org|adoc|pdf|tex)$/i.test(path) || /(^|\/)[^./]+$/.test(path)
function resolve(base, target) {
  const out = target.startsWith('/') ? [] : base.split('/').slice(0, -1)
  for (const part of target.split(/[?#]/)[0].split('/')) {
    if (part === '..') out.pop()
    else if (part && part !== '.') out.push(part)
  }
  return out.join('/')
}
function inline(text, e, path) {
  const out = document.createDocumentFragment()
  const exp =
    /(`+)(.+?)\1|\[([^\]]*)\]\(\s*<?([^)\s>]+)>?[^)]*\)|\*\*(.+?)\*\*|__(.+?)__|(?<![\w*])\*([^*\s][^*]*?)\*(?![\w*])|(?<!\w)_([^_\s][^_]*?)_(?!\w)|<?(https?:\/\/[^\s<>)]+[^\s<>).,;:'"])>?/g
  let at = 0
  for (const m of text.matchAll(exp)) {
    out.append(text.slice(at, m.index))
    at = m.index + m[0].length
    const [, , code, label, target, strong, strong2, em, em2, url] = m
    if (code) out.append(el('code', '', code))
    else if (url || target) {
      const href = url || target
      const inner = url ? url : inline(label, e, path)
      if (/^https?:\/\//i.test(href)) {
        const a = link(inner, href)
        a.target = '_blank'
        a.rel = 'noopener noreferrer'
        if (a.textContent.trim()) out.append(a)
      } else if (/^[a-z][a-z\d+.-]*:|^#/i.test(href) || !e || !resolve(path, href)) out.append(inner)
      else {
        let file = resolve(path, href)
        try {
          file = decodeURIComponent(file)
        } catch {}
        out.append(/\.\w+$/.test(file) ? link(inner, fileLink(e, file)) : inner)
      }
    } else
      out.append(
        strong || strong2
          ? el('strong', '', inline(strong || strong2, e, path))
          : el('em', '', inline(em || em2, e, path)),
      )
  }
  out.append(text.slice(at))
  return out
}
const entities = { '&nbsp;': ' ', '&lt;': '<', '&gt;': '>', '&quot;': '"', '&#39;': "'", '&amp;': '&' }
const tidyHtml = (text) =>
  text
    .replace(/<!--[\s\S]*?-->/g, '')
    .replace(
      /<h([1-6])\b[^>]*>([\s\S]*?)<\/h\1>/gi,
      (_, n, t) => '\n' + '#'.repeat(n) + ' ' + t.replace(/\s+/g, ' ') + '\n',
    )
    .replace(/<br\s*\/?>|<\/(p|div|li|summary|tr)>/gi, '\n')
    .replace(/<\/?[a-z][^<>]*>/gi, '')
    .replace(/!\[[^\]]*\](\([^)]*\)|\[[^\]]*\])/g, '')
    .replace(/\[\s*\]\([^)]*\)/g, '')
    .replace(/&(nbsp|lt|gt|quot|#39|amp);/g, (m) => entities[m])
function markdown(source, e, path, clean = tidyHtml) {
  const out = el('div', 'prose')
  source
    .replace(/\r/g, '')
    .replace(/^---\n[\s\S]*?\n---\n/, '')
    .split(/^([ \t]*(?:```|~~~)[^`\n]*\n[\s\S]*?(?:^[ \t]*(?:```|~~~)[ \t]*$|$(?![\s\S])))/m)
    .forEach((part, i) => {
      if (i % 2) {
        const lines = part.split('\n')
        const lang = lines.shift().replace(/[\s`~]/g, '')
        if (/^\s*(```|~~~)/.test(lines.at(-1) || '')) lines.pop()
        const indent = Math.min(...lines.filter((l) => l.trim()).map((l) => l.search(/\S/)), 40)
        out.append(
          codeBlock(lines.map((l) => l.slice(indent)).join('\n'), {
            path: 'x.' + (lang === 'cpp' ? 'cpp' : lang),
          }),
        )
      } else blocks(clean(part).split('\n'), out, e, path)
    })
  return out
}
function blocks(lines, out, e, path) {
  const text = (s) => inline(s, e, path)
  const bullet = /^(\s*)([-*+]|\d+[.)])\s+(.*)/
  for (let i = 0; i < lines.length; ) {
    const line = lines[i]
    const head = /^\s{0,3}(#{1,6})\s+(.*?)\s*#*$/.exec(line)
    if (!line.trim()) i++
    else if (head) {
      if (head[2].trim()) out.append(el('h' + Math.min(6, head[1].length + 1), '', text(head[2])))
      i++
    } else if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) {
      out.append(el('hr'))
      i++
    } else if (/^\s*>/.test(line)) {
      const quote = []
      while (i < lines.length && /^\s*>/.test(lines[i]))
        quote.push(lines[i++].replace(/^\s*>\s?(\[![A-Z]+\])?/, ''))
      const node = el('blockquote')
      blocks(quote, node, e, path)
      out.append(node)
    } else if (line.includes('|') && /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/.test(lines[i + 1] || '')) {
      const cells = (row, tag) =>
        el(
          'tr',
          '',
          ...row
            .trim()
            .replace(/^\||\|$/g, '')
            .split('|')
            .map((c) => el(tag, '', text(c.trim()))),
        )
      const body = el('tbody')
      const table = el('table', '', el('thead', '', cells(line, 'th')), body)
      for (i += 2; i < lines.length && lines[i].includes('|'); i++) body.append(cells(lines[i], 'td'))
      out.append(box('tablewrap', table))
    } else if (bullet.test(line)) {
      const stack = []
      for (let m; i < lines.length && lines[i].trim(); i++) {
        if ((m = bullet.exec(lines[i]))) {
          const depth = m[1].replace(/\t/g, '    ').length
          while (stack.length > 1 && depth < stack.at(-1).depth) stack.pop()
          if (!stack.length || depth > stack.at(-1).depth + 1) {
            const list = el(/\d/.test(m[2]) ? 'ol' : 'ul')
            if (/\d/.test(m[2])) list.start = parseInt(m[2])
            ;(stack.at(-1)?.list.lastChild || out).append(list)
            stack.push({ depth, list })
          }
          const task = /^\[([ xX])\]\s+/.exec(m[3])
          stack
            .at(-1)
            .list.append(
              el(
                'li',
                '',
                task && (task[1] === ' ' ? '☐ ' : '☑ '),
                text(task ? m[3].slice(task[0].length) : m[3]),
              ),
            )
        } else stack.at(-1).list.lastChild.append(' ', text(lines[i].trim()))
      }
    } else {
      const words = [line.trim()]
      while (++i < lines.length && lines[i].trim() && !/^\s*(#{1,6}\s|>|[-*+]\s|\d+[.)]\s)/.test(lines[i]))
        words.push(lines[i].trim())
      out.append(el('p', '', text(words.join(' '))))
    }
  }
}

// Shared pieces
function heading(title, action, href) {
  return box('heading', el('h2', '', title), action && link(action, href, 'more'))
}
function pageTitle(text) {
  const h1 = el('h1', '', text)
  h1.tabIndex = -1
  return h1
}
function empty(title, text, ...actions) {
  return box(
    'empty',
    el('strong', '', title),
    el('p', '', text),
    actions.length && box('actions', ...actions),
  )
}
const skeleton = () => box('skeleton', el('i'), el('i'), el('i'))
const tag = (e) => e.label !== 'unknown' && el('span', 'tag ' + e.label, labels[e.label])
const facts = (e) =>
  box(
    'meta',
    e.folder && el('span', '', e.folder),
    e.domains[0] !== 'Other' && el('span', '', e.domains.slice(0, 2).join(', ')),
    Object.keys(e.tools).length > 0 && el('span', '', Object.keys(e.tools).slice(0, 4).join(', ')),
  )
// One row per project. Other checkouts of the same project open underneath it.
function projectRow(e, others = [], compact) {
  const row = box(
    'project',
    box('top', el('h3', '', link(e.title, wikiLink(e), 'cover')), tag(e), dateTag(e.updated)),
    el('p', '', e.about),
    facts(e),
  )
  if (compact) row.classList.add('compact')
  if (others.length) {
    const list = box('copies', ...others.map(copyRow))
    list.hidden = true
    const toggle = btn(
      plural(others.length, 'other copy', 'other copies'),
      () => {
        list.hidden = !list.hidden
        toggle.setAttribute('aria-expanded', String(!list.hidden))
      },
      'toggle',
    )
    toggle.setAttribute('aria-expanded', 'false')
    row.querySelector('.meta').append(toggle)
    row.append(list)
  }
  return row
}
const copyRow = (e) => {
  const a = link('', wikiLink(e), 'copy')
  a.append(el('span', 'place', e.place), dateTag(e.updated))
  return a
}
const collapse = (list) => [...groupBy(list, sameProject).values()]
function pathText(path) {
  const cut = path.lastIndexOf('/') + 1
  return el('span', 'path', path.slice(0, cut), el('b', '', path.slice(cut)))
}
function cite(n, e, source) {
  const node = btn(String(n), () => peek(e, source), 'cite')
  node.setAttribute('aria-label', 'Source ' + n + ': ' + source.label)
  node.title = source.label
  return node
}
function commitOf(h) {
  const parts = h.label.split(' · ')
  return { day: parts.shift(), sha: parts.pop(), author: parts.join(' · '), text: h.text, e: byId.get(h.id) }
}
function commitList(hits, { grouped = true } = {}) {
  const out = box('timeline')
  for (const [day, all] of groupBy(hits.map(commitOf), (c) => c.day)) {
    const body = box('commits')
    let last
    for (const c of all) {
      if (grouped && c.e !== last) body.append(el('h3', '', link(c.e.title, wikiLink(c.e))))
      last = c.e
      body.append(
        box(
          'commit',
          el('p', '', marked(c.text)),
          box('meta', el('span', '', c.author), el('code', '', c.sha)),
        ),
      )
    }
    out.append(el('section', 'day', el('h2', '', when(day, 'day')), body))
  }
  return out
}

// Peek at a cited source beside the page, without leaving it.
function lineRange(label) {
  const m = /:(\d+)-(\d+)$/.exec(label)
  return m ? [+m[1], +m[2]] : [0, 0]
}
// Very long lines are split across excerpts. Only number lines when the text matches its stated range.
const firstLine = (text, start, end) => (start && text.split('\n').length === end - start + 1 ? start : 0)
function rendered(text, path, start, e) {
  if (isMarkdown(path)) return markdown(text, e, path)
  if (isProse(path)) return el('pre', 'plaintext', text)
  return codeBlock(text, { path, start })
}
function peek(e, source) {
  const path = source.path || ''
  $('dialogTitle').textContent = e.title
  $('detail').replaceChildren(
    box('meta', el('span', 'place', source.label), path && link('Open file', fileLink(e, path), 'more')),
    path
      ? rendered(source.text, path, firstLine(source.text, ...lineRange(source.label)), e)
      : el('pre', 'plaintext', source.text),
  )
  $('dialog').showModal()
  $('detail').scrollTop = 0
  $('dialogTitle').focus()
}

// Overview
async function home(seq) {
  const recent = collapse([...entries].sort(orders.recent[1]))
  const mine = collapse(entries.filter(team).sort(orders.recent[1]))
  const domains = box('domains')
  for (const [name, n] of tally(entries, (e) => e.domains)) {
    const a = link('', to('projects', { domain: name }))
    a.append(icon(name), el('b', '', name), el('small', '', plural(n, 'project')))
    domains.append(a)
  }
  const commits = box('feed', skeleton())
  const spaces = tally(entries, (e) => [e.space]).filter(([, n]) => n > 2)
  const missing = collapse(entries.filter((e) => !e.readme)).length
  const oldest = Math.min(...entries.map((e) => e.first))
  const added = collapse(entries.filter((e) => e.first > oldest).sort((a, b) => b.first - a.first)).slice(
    0,
    4,
  )
  $('content').replaceChildren(
    el('section', '', heading('Research areas'), domains),
    box(
      'columns',
      box(
        'stack',
        el(
          'section',
          '',
          heading('Recently active', 'All projects', to('projects')),
          ...recent.slice(0, 7).map(([e, ...o]) => projectRow(e, o, true)),
        ),
        mine.length > 0 &&
          el(
            'section',
            '',
            heading(teamHeading(), 'View all', to('projects', { category: 'team' })),
            ...mine.slice(0, 4).map(([e, ...o]) => projectRow(e, o, true)),
          ),
      ),
      el(
        'aside',
        'stack',
        el('section', '', heading('Latest commits', 'All activity', '#activity'), commits),
        added.length > 0 &&
          el('section', '', heading('New to the index'), ...added.map(([e]) => copyLine(e))),
        spaces.length > 0 && el('section', '', heading('Workspaces'), chips(spaces, 'space')),
        el(
          'section',
          '',
          heading('Technologies'),
          chips(tally(entries, (e) => Object.keys(e.tools)).slice(0, 14), 'tool'),
        ),
        missing > 0 &&
          el(
            'p',
            'note',
            link(
              plural(missing, 'project') + ' without a README',
              to('projects', { missing: 'yes' }),
              'more',
            ),
          ),
      ),
    ),
  )
  try {
    const { hits } = await api('search', { q: '', mode: 'history' })
    if (seq !== view) return
    const groups = groupBy(hits.map(commitOf), (c) => c.e)
    commits.replaceChildren(
      ...[...groups]
        .slice(0, 5)
        .map(([e, all]) =>
          box(
            'feeditem',
            box('top', link(e.title, wikiLink(e, 'commits'), 'cover'), dateTag(all[0].day)),
            el('p', '', all[0].text),
            el(
              'small',
              '',
              all[0].author + (all.length > 1 ? ' and ' + plural(all.length - 1, 'more commit') : ''),
            ),
          ),
        ),
    )
  } catch {
    commits.replaceChildren(el('p', 'note', 'Commits are unavailable right now.'))
  }
}
function copyLine(e) {
  const a = copyRow(e)
  a.firstChild.replaceWith(el('b', '', e.title))
  return a
}
function chips(pairs, key) {
  return box(
    'chips',
    ...pairs.map(([v, n]) => {
      const a = link(valueName(key, v), to('projects', { [key]: v }))
      a.append(el('small', '', n))
      return a
    }),
  )
}

// Projects and search results
const tests = {
  category: (e, v) => (v === 'team' ? team(e) : e.label === v),
  domain: (e, v) => e.domains.includes(v),
  tool: (e, v) => !!e.tools[v],
  space: (e, v) => e.space === v,
  missing: (e) => !e.readme,
  project: (e, v) => e.id === +v,
}
const matching = (skip) =>
  entries.filter((e) =>
    Object.entries(tests).every(([k, test]) => k === skip || !params.get(k) || test(e, params.get(k))),
  )
const facetNames = { category: 'Type', domain: 'Research area', tool: 'Technology', space: 'Workspace' }
const opened = new Set()
function valueName(key, v) {
  if (key === 'category') return v === 'team' ? teamHeading() : labels[v] || v
  if (key === 'missing') return 'No README'
  if (key === 'space') return entries.find((e) => e.space === v)?.place.split('/')[0] || v
  if (key === 'project') return byId.get(+v)?.title || 'Project'
  return v
}
function facet(key) {
  const pool = matching(key)
  const values = {
    category: (e) => (team(e) ? ['team', e.label] : [e.label]),
    domain: (e) => e.domains,
    tool: (e) => Object.keys(e.tools),
    space: (e) => [e.space],
  }[key]
  const current = params.get(key)
  let pairs = tally(pool, values)
  // Team work comes first and unverified last. The team bucket already covers originals and forks.
  if (key === 'category') {
    const place = (v) => (v === 'team' ? 0 : v === 'unknown' ? 2 : 1)
    pairs = pairs.filter(([v]) => v === current || !['original', 'fork'].includes(v))
    pairs.sort(([a], [b]) => place(a) - place(b))
  }
  if (key === 'space') pairs = pairs.filter(([v, n]) => n > 1 || v === current)
  if (current && !pairs.some(([v]) => v === current)) pairs.unshift([current, 0])
  const limit = 6
  const all = pairs.length <= limit + 1 || opened.has('all ' + key)
  const head = el('summary', '', facetNames[key])
  if (current) head.append(el('span', '', valueName(key, current)))
  head.append(icon('chevron'))
  const node = el('details', 'facet', head)
  node.open = opened.has(key)
  node.ontoggle = () => opened[node.open ? 'add' : 'delete'](key)
  const links = pairs.map(([v, n], i) => {
    const on = v === current
    const a = link(valueName(key, v), refine({ [key]: on ? '' : v }))
    if (listing()) a.append(el('small', '', n))
    if (on) a.setAttribute('aria-current', 'true')
    a.hidden = !all && i >= limit && !on
    return a
  })
  const list = box('options', ...links)
  if (!all)
    list.append(
      btn(
        `${pairs.length - limit} more`,
        (event) => {
          opened.add('all ' + key)
          links.forEach((a) => (a.hidden = false))
          event.target.remove()
          links[limit].focus()
        },
        'more',
      ),
    )
  node.append(list)
  return node
}
function sidebar() {
  const q = params.get('q')
  const shown = listing() ? 'projects' : params.get('mode') || 'auto'
  const sources = el('nav', 'sources')
  sources.setAttribute('aria-label', 'Search in')
  for (const [mode, name] of Object.entries(modes)) {
    if (mode === 'auto' && !q) continue
    const a = link(name, refine({ mode: mode === 'projects' && !q ? '' : mode }))
    a.prepend(icon(mode))
    if (mode === shown) a.setAttribute('aria-current', 'page')
    sources.append(a)
  }
  const aside = el('aside', 'sidebar', sources)
  if (params.get('project')) return aside
  const keys = ['category', 'domain', 'tool', ...(listing() ? ['space'] : [])]
  const panel = box('facets', el('h2', '', 'Filter by'), ...keys.map(facet))
  panel.id = 'facets'
  panel.classList.toggle('open', opened.has('panel'))
  const n = keys.filter((k) => params.get(k)).length + !!params.get('missing')
  const toggle = btn(n ? `Filters (${n})` : 'Filters', () => {
    const on = panel.classList.toggle('open')
    opened[on ? 'add' : 'delete']('panel')
    toggle.setAttribute('aria-expanded', String(on))
  })
  toggle.id = 'filterToggle'
  toggle.setAttribute('aria-expanded', String(opened.has('panel')))
  toggle.setAttribute('aria-controls', 'facets')
  aside.append(toggle, panel)
  requestAnimationFrame(() => {
    const on = sources.querySelector('[aria-current]')
    if (on) sources.scrollLeft = on.offsetLeft - 60
  })
  return aside
}
function applied() {
  const out = box('applied')
  for (const key of ['project', 'category', 'domain', 'tool', 'space', 'missing']) {
    if (!params.get(key)) continue
    const a = link(valueName(key, params.get(key)), refine({ [key]: '' }))
    a.setAttribute('aria-label', 'Remove filter: ' + a.textContent)
    a.append(icon('close'))
    out.append(a)
  }
  const cleared = refine({ project: '', category: '', domain: '', tool: '', space: '', missing: '' })
  if (out.childElementCount > 1) out.append(link('Clear all', cleared, 'more'))
  out.cleared = cleared
  return out
}
function excerpt(h) {
  const e = byId.get(h.id)
  const words = terms()
  const node = box('excerpt')
  const name = btn('', () => peek(e, h), 'filename')
  name.append(pathText(h.label))
  name.title = 'Preview this excerpt'
  node.append(
    box('top', name, h.path && link('Open file', fileLink(e, h.path, lineRange(h.label)[0]), 'more')),
  )
  if (!['code', 'config'].includes(h.kind)) {
    node.append(
      el(
        'p',
        '',
        marked(
          clip(
            tidyHtml(h.text)
              .replace(/[#*`|]+|-{3,}/g, ' ')
              .replace(/\s+/g, ' ')
              .trim(),
            340,
          ),
        ),
      ),
    )
    return node
  }
  const lines = h.text.split('\n')
  const phrase = (params.get('q') || '').toLowerCase()
  const score = lines.map((l) => {
    const s = l.toLowerCase()
    return (phrase && s.includes(phrase) ? 100 : 0) + words.filter((w) => s.includes(w)).length
  })
  const best = Math.max(...score)
  const hit = best ? score.indexOf(best) : 0
  let from = Math.max(0, hit - 2)
  let end = Math.min(lines.length, from + 8)
  while (from < hit && !lines[from].trim()) from++
  while (end > hit + 1 && !lines[end - 1].trim()) end--
  node.append(
    codeBlock(h.text, {
      path: h.path,
      start: firstLine(h.text, ...lineRange(h.label)),
      from,
      to: end,
      hit: best ? hit : -1,
      words,
    }),
  )
  return node
}
function resultList(hits) {
  const out = box('results')
  for (const all of groupBy(hits, (h) => (h.kind === 'people' ? h : h.id)).values()) {
    const e = byId.get(all[0].id)
    if (all[0].kind === 'people') {
      const [, n, day] = /^(\d+).*?(\d{4}-\d\d-\d\d)?$/.exec(all[0].text) || []
      const a = link(
        marked(all[0].label),
        to('projects', { q: all[0].label, mode: 'history', project: e.id }),
        'cover',
      )
      out.append(
        box(
          'project compact',
          box('top', el('h3', '', a), dateTag(day)),
          box('meta', el('span', '', n ? plural(+n, 'commit') : all[0].text), el('span', 'place', e.place)),
        ),
      )
      continue
    }
    const found = all.filter((h) => h.kind !== 'project')
    const node = el('article', 'result', projectRow(e))
    if (found.length) {
      node.classList.add('found')
      if (found.length === all.length) node.querySelector('.project p').remove()
      node.append(excerpt(found[0]))
    }
    if (found.length > 1)
      node.append(
        el(
          'details',
          '',
          el('summary', '', plural(found.length - 1, 'more match', 'more matches') + ' in this project'),
          ...found.slice(1).map(excerpt),
        ),
      )
    out.append(node)
  }
  return out
}
function searchView(title, note, extra, ...body) {
  const chosen = applied()
  const main = el(
    'div',
    'main',
    box('pagehead', el('div', '', pageTitle(title), el('p', 'note', note)), extra),
  )
  if (chosen.childElementCount) main.append(chosen)
  main.append(...body)
  $('content').replaceChildren(box('browse', sidebar(), main))
  return { main, cleared: chosen.cleared }
}
function projectsView() {
  const order = orders[params.get('sort')] ? params.get('sort') : 'recent'
  const groups = collapse(matching().sort(orders[order][1]))
  const sort = el('select', '', ...Object.entries(orders).map(([v, [name]]) => new Option(name, v)))
  sort.id = 'sort'
  sort.value = order
  sort.onchange = () => go(refine({ sort: sort.value === 'recent' ? '' : sort.value }))
  const total = copies.size
  const checkouts = groups.reduce((n, g) => n + g.length, 0)
  const note =
    (groups.length === total
      ? plural(total, 'project')
      : `${fmt(groups.length)} of ${plural(total, 'project')}`) +
    (checkouts > groups.length ? `, ${fmt(checkouts)} checkouts` : '')
  const list = box('results')
  let year
  for (const [e, ...others] of groups) {
    const y = e.updated.slice(0, 4) || 'No Git history'
    if (order === 'recent' && y !== year) list.append(el('h2', 'year', y))
    year = y
    list.append(projectRow(e, others))
  }
  const area = params.get('domain') || params.get('tool')
  const view = searchView(
    'Projects' + (area ? ': ' + area : ''),
    note,
    el('label', 'sort', 'Sort by ', sort),
    list,
  )
  if (!groups.length)
    list.append(
      empty(
        'No projects fit these filters',
        'Remove a filter to see more.',
        link('Clear filters', view.cleared, 'action'),
      ),
    )
}
async function searchPage(seq) {
  if (listing()) return projectsView()
  const q = params.get('q') || ''
  const mode = params.get('mode') || 'auto'
  const title = q ? '“' + clip(q, 90) + '”' : mode === 'history' ? 'Activity' : modes[mode]
  const wants = params.get('ask')
  const ask = q && (wants !== 'deep' || ui.research) && wants
  const { main, cleared } = searchView(title, 'Searching…', q && !ask && deepLink(), skeleton())
  const query = {
    q,
    mode,
    category: params.get('category') || '',
    domain: params.get('domain') || '',
    tool: params.get('tool') || '',
    project: +params.get('project') || null,
  }
  const { hits, route } = await api('search', query)
  if (seq !== view) return
  const where = modes[route].toLowerCase()
  const n = plural(hits.length, 'top match', 'top matches')
  const note = main.querySelector('.note')
  if (!hits.length) note.textContent = 'No matches in ' + where
  else if (!q)
    note.textContent =
      route === 'history' ? `The ${hits.length} most recent commits` : `First ${hits.length} entries`
  else note.textContent = mode === 'auto' ? `${n}, chosen mainly from ${where}` : `${n} in ${where}`
  if (['history', 'people'].includes(route)) note.textContent += '. ' + upstreamNote()
  main
    .querySelector('.skeleton')
    .replaceWith(
      hits.length
        ? route === 'history'
          ? commitList(hits)
          : resultList(hits)
        : empty(
            'Nothing found',
            'Try fewer words, or search somewhere wider.',
            ...(mode !== 'auto' && q ? [link('Search all sources', refine({ mode: '' }), 'action')] : []),
            ...(main.querySelector('.applied') ? [link('Clear filters', cleared, 'action')] : []),
          ),
    )
  if (ask === 'deep') main.querySelector('.pagehead').after(deepResearch(query, seq))
  else if (ask) {
    const reply = el('section', 'reply')
    reply.setAttribute('aria-live', 'polite')
    main.querySelector('.pagehead').after(reply)
    askGemma(reply, query, seq)
  }
}
// Text with references such as [1] or [1, 3] turned into buttons that open the source.
function withCites(text, hits, rest) {
  const frag = document.createDocumentFragment()
  text.split(/(\[\d+(?:\s*,\s*\d+)*\])/).forEach((part, i) => {
    const refs = i % 2 ? part.match(/\d+/g).map(Number) : []
    if (refs.length && refs.every((n) => hits[n - 1]))
      frag.append(...refs.map((n) => cite(n, byId.get(hits[n - 1].id), hits[n - 1])))
    else frag.append(rest(part))
  })
  return frag
}
const renderAnswer = (node, answer, hits) => node.replaceChildren(withCites(answer, hits, inline))
// The clock on a card that is waiting for the model. Leaving the page ends the request.
function stopwatch(controller, seq) {
  const clock = el('small')
  clock.setAttribute('aria-hidden', 'true')
  const began = Date.now()
  const tick = () => {
    const s = Math.floor((Date.now() - began) / 1000)
    clock.textContent = Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0')
  }
  tick()
  const timer = setInterval(() => {
    if (seq === view) return tick()
    clearInterval(timer)
    controller.abort()
  }, 1000)
  return { clock, timer, seconds: () => (Date.now() - began) / 1000 }
}
async function askGemma(reply, query, seq) {
  const key = 'ask' + JSON.stringify(query)
  const renderDone = (answer, hits) => {
    const text = el('p', 'answer')
    renderAnswer(text, answer, hits)
    reply.replaceChildren(
      box('top', el('h2', '', `${ui.assistant}’s answer`), el('small', '', 'Generated. Check the sources.')),
      text,
      hits.length > 0 && sourceList(hits, (h) => byId.get(h.id), true),
      deepLink(),
    )
  }
  if (cache.has(key)) {
    try {
      const { answer, hits } = await cache.get(key)
      if (seq === view) renderDone(answer, hits)
      return
    } catch {}
  }
  const controller = new AbortController()
  const { clock, timer } = stopwatch(controller, seq)
  const title = el('h2', '', `${ui.assistant} is reading the sources`)
  const text = el('p', 'answer')
  const note = el(
    'p',
    'note',
    'The first question after a break can take a few minutes. Search results are ready below.',
  )
  reply.replaceChildren(box('top', title, clock), note)
  try {
    let answer = ''
    let hits = []
    const data = await stream('ask', query, controller.signal, (name, data) => {
      if (seq !== view) controller.abort()
      else if (name === 'sources') {
        hits = data.hits || []
        if (hits.length) reply.append(sourceList(hits, (h) => byId.get(h.id), true))
      } else if (name === 'token') {
        if (!answer) {
          title.textContent = `${ui.assistant}’s answer`
          note.replaceWith(text)
        }
        answer += data.text || ''
        renderAnswer(text, answer, hits)
      } else if (name === 'error') {
        throw Error(data.error || `${ui.assistant} could not answer. Search remains available.`)
      }
    })
    if (data) ({ answer, hits } = data)
    else if (!answer) throw Error(`${ui.assistant} returned an empty response.`)
    if (controller.signal.aborted) return
    cache.set(key, Promise.resolve({ answer, hits }))
    if (seq === view) renderDone(answer, hits)
  } catch (error) {
    if (controller.signal.aborted || seq !== view) return
    reply.replaceChildren(
      el('h2', '', 'No answer this time'),
      el('p', 'note', error.message),
      btn('Try again', () => askGemma(reply, query, seq)),
    )
  } finally {
    clearInterval(timer)
  }
}

// Deep research: several lines of enquiry are followed at once, then a longer answer is written.
let research // The run in progress, stopped as soon as the page changes.
function deepLink() {
  if (!ui.research) return ''
  const a = link(icon('deep'), refine({ ask: 'deep' }), 'more deeper')
  a.append('Research this in depth')
  return a
}
// Models like to write $0.2$ or $\text{clip\_param}$ even when told not to.
const plainMath = (text) =>
  text.replace(/\$([^$\n]+)\$/g, (all, math) =>
    /^[\d.,e+-]+$|\\[a-z]/i.test(math)
      ? math.replace(/\\text\{([^}]*)\}/g, '$1').replace(/\\([a-z_])/gi, '$1')
      : all,
  )
function renderReport(node, answer, hits) {
  // The answer is not HTML, so tags in it stay visible as text.
  const out = markdown(answer, null, '', plainMath)
  const walker = document.createTreeWalker(out, NodeFilter.SHOW_TEXT)
  const texts = []
  while (walker.nextNode()) texts.push(walker.currentNode)
  for (const text of texts)
    if (!text.parentNode.closest('code, pre, a')) text.replaceWith(withCites(text.data, hits, String))
  // Leave finished paragraphs alone, so sources can be opened while the rest is being written.
  const next = [...out.childNodes]
  let same = 0
  while (same < next.length && node.childNodes[same]?.isEqualNode(next[same])) same++
  while (node.childNodes.length > same) node.lastChild.remove()
  node.append(...next.slice(same))
}
function duration(seconds) {
  const s = Math.round(seconds)
  return s < 60 ? s + ' s' : Math.floor(s / 60) + ' min' + (s % 60 ? ' ' + (s % 60) + ' s' : '')
}
// Returns the card at once and fills it in as the research goes on.
function deepResearch(query, seq) {
  const key = 'deep' + JSON.stringify(query)
  if (cache.has(key)) return cache.get(key)
  const controller = (research = new AbortController())
  const { clock, timer, seconds } = stopwatch(controller, seq)
  const title = el('h2', '', 'Planning the research')
  title.tabIndex = -1
  title.setAttribute('aria-live', 'polite')
  const stop = btn('Stop', () => {
    controller.abort()
    finish('Research stopped', answer && 'The answer is unfinished.', 'Start again')
    cache.set(key, card)
  })
  const top = box('top', title, clock, stop)
  const note = el('p', 'note', 'This usually takes a few minutes. Keep this page open.')
  const checks = el('span')
  const summary = el('summary', '', checks, icon('chevron'))
  const trail = el('details', 'trail', summary)
  trail.open = summary.hidden = true
  const text = box('prose report')
  const card = el('section', 'reply deep running', top, note, trail, text)
  const tasks = []
  const steps = new Map()
  let answer = ''
  let hits = []
  let done

  const fold = () => {
    checks.textContent = 'Checked ' + plural(done?.steps ?? steps.size, 'thing')
    if (!summary.hidden) return
    note.remove()
    const focused = trail.contains(document.activeElement)
    for (const { row } of tasks) row.open = row.dataset.done = true
    summary.hidden = trail.open = false
    if (!steps.size) trail.remove()
    else if (focused) summary.focus()
  }
  const finish = (heading, problem, retry) => {
    clearInterval(timer)
    const focused = document.activeElement === stop
    fold()
    checks.textContent += ' in ' + duration(done?.seconds ?? seconds())
    title.textContent = heading
    card.classList.remove('running')
    top.replaceChildren(title, answer && !retry ? el('small', '', 'Generated. Check the sources.') : '')
    const again =
      retry &&
      btn(retry, () => {
        cache.delete(key)
        const next = deepResearch(query, view)
        card.replaceWith(next)
        next.querySelector('.action').focus()
      })
    if (!answer) text.remove()
    if (problem) card.append(el('p', 'note', problem))
    if (again) card.append(again)
    if (answer && hits.length) card.append(sourceList(hits, (h) => byId.get(h.id), true))
    if (focused) (again || title).focus({ preventScroll: true })
  }
  const on = {
    plan(data) {
      title.textContent = 'Looking into ' + plural(data.tasks.length, 'question')
      for (const question of data.tasks) {
        const now = el('small', '', 'Getting started')
        const list = el('ul')
        const row = el(
          'details',
          'task',
          el('summary', '', el('i'), el('b', '', question), icon('chevron'), now),
          list,
        )
        tasks.push({ row, now, list })
        trail.append(row)
      }
    },
    step({ task, id, label, state, found }) {
      if (!tasks[task]) return
      const { now, list } = tasks[task]
      const name = task + ':' + id
      if (!steps.has(name)) {
        const item = el('li', '', el('span', '', label))
        steps.set(name, item)
        list.append(item)
      }
      const item = steps.get(name)
      const result = found || (state === 'failed' && 'Failed')
      if (result && item.childElementCount < 2) item.append(el('small', '', result))
      now.replaceChildren(...[...item.childNodes].map((part) => part.cloneNode(true)))
    },
    task({ task }) {
      if (!tasks[task]) return
      const { row, now, list } = tasks[task]
      row.dataset.done = true
      now.textContent = 'Done, ' + plural(list.childElementCount, 'step')
    },
    writing() {
      title.textContent = 'Writing the answer'
      fold()
    },
    sources(data) {
      hits = data.hits || []
    },
    token(data) {
      if (!answer) on.writing()
      answer += data.text || ''
      renderReport(text, answer, hits)
    },
    done(data) {
      done = data
    },
    error(data) {
      throw Error(data.error || 'The research could not be finished.')
    },
  }
  stream('research', query, controller.signal, (name, data) => {
    if (!controller.signal.aborted) on[name]?.(data)
  })
    .then(() => {
      if (!done) throw Error('The connection was lost.')
      if (!answer) throw Error(`${ui.assistant} returned an empty response.`)
      if (controller.signal.aborted) return
      finish('Deep research findings')
      cache.set(key, card)
    })
    .catch((error) => {
      if (controller.signal.aborted) return
      // Browsers word network errors in their own way, so only show messages written for people.
      const reason = error.name === 'Error' ? error.message : 'The connection was lost.'
      if (answer) finish('Deep research findings', 'The answer was cut short. ' + reason, 'Try again')
      else finish('No answer this time', reason, 'Try again')
    })
  return card
}
function sourceList(sources, owner, named) {
  return box(
    'sourcelist',
    ...sources.map((s, i) => {
      const e = owner(s)
      const node = btn('', () => peek(e, s), 'source')
      node.append(el('span', 'cite', i + 1), named ? el('b', '', e.title) : '', pathText(s.label))
      return node
    }),
  )
}

// Project pages
function remember(e) {
  const list = (store.get('summer.recent') || '').split(',').filter((uid) => uid && uid !== e.uid)
  store.set('summer.recent', [e.uid, ...list].slice(0, 5).join(','))
}
async function readFile(e, path) {
  const { sections, more } = await api('files', { project: e.id, path })
  const parts = []
  for (const s of sections) {
    const last = parts.at(-1)
    if (last && !s.part && !last.part && s.start === last.start && s.end === last.end) last.text += s.body
    else if (last && !s.part && !last.part && s.start > last.end) {
      last.text += '\n'.repeat(s.start - last.end) + s.body
      last.end = s.end
    } else parts.push({ part: s.part, start: s.start, end: s.end, first: s.start, text: s.body })
  }
  return { parts, more }
}
function projectHead(e) {
  const copy = btn(
    'Copy path',
    async () => {
      try {
        await navigator.clipboard.writeText(e.root)
        copy.textContent = 'Copied'
      } catch {
        // The clipboard API needs a secure origin (HTTPS or localhost). Select the path instead.
        getSelection().selectAllChildren(rootPath)
        copy.textContent = 'Path selected'
      }
      setTimeout(() => (copy.textContent = 'Copy path'), 2000)
    },
    'more',
  )
  const rootPath = el('span', 'place', e.root)
  const nav = el('nav', 'tabs')
  nav.setAttribute('aria-label', e.title)
  for (const [id, name] of Object.entries(tabs)) {
    const a = link(name, wikiLink(e, id))
    if (id === 'files' && e.files) a.append(el('small', '', fmt(e.files)))
    if (id === 'commits' && e.commits) a.append(el('small', '', fmt(e.commits)))
    if (id === tab) a.setAttribute('aria-current', 'page')
    nav.append(a)
  }
  return box(
    'projecthead',
    box(
      'crumbs',
      link('Projects', to('projects')),
      el('span', '', '/'),
      link(valueName('space', e.space), to('projects', { space: e.space })),
    ),
    box('top', pageTitle(e.title), tag(e)),
    box('meta', rootPath, copy),
    nav,
  )
}
async function projectPage(e, seq) {
  if (!e) throw Error('This project is no longer in the index.')
  remember(e)
  const body = box('tabbody')
  $('content').replaceChildren(projectHead(e), body)
  if (tab === 'files') return params.get('path') ? filePage(e, body, seq) : filesTab(e, body)
  if (tab === 'commits' || tab === 'people') {
    body.append(skeleton())
    const { hits } = await api('search', {
      q: '',
      mode: tab === 'people' ? 'people' : 'history',
      project: e.id,
    })
    if (seq !== view) return
    if (!hits.length)
      return body.replaceChildren(empty('No Git history', 'This checkout has no readable commits.'))
    if (tab === 'commits') {
      const note =
        hits.length < e.commits
          ? `The latest ${hits.length} of ${plural(e.commits, 'commit')}. Search above to find older ones.`
          : ''
      return body.replaceChildren(el('p', 'note', note), commitList(hits, { grouped: false }))
    }
    const rows = hits.map((h) => {
      const [, n, day] = /^(\d+).*?(\d{4}-\d\d-\d\d)?$/.exec(h.text) || []
      return { name: h.label, n: +n || 0, day }
    })
    const list = box('people')
    for (const r of rows) {
      const bar = el('i')
      bar.style.width = (r.n / rows[0].n) * 100 + '%'
      const a = link('', to('projects', { q: r.name, mode: 'history', project: e.id }))
      a.append(
        el('b', '', r.name),
        el('span', 'track', bar),
        el('small', '', plural(r.n, 'commit')),
        dateTag(r.day),
      )
      list.append(a)
    }
    return body.replaceChildren(
      el('p', 'note', 'Counts come from Git. ' + upstreamNote()),
      list,
    )
  }
  return overviewTab(e, body, seq)
}
function detailsPanel(e) {
  const rows = [
    [
      'Type',
      el('span', '', e.label === 'unknown' ? 'Unverified' : labels[e.label]),
      el('small', '', (e.manual ? 'Set by an administrator' : e.reason) + '.'),
    ],
    ['Last commit', e.updated ? when(e.updated, 'full') : 'No Git history'],
    ['Git origin', e.origin || 'Not recognized'],
    ['Revision', e.head ? el('code', '', e.head.slice(0, 10)) : 'README only'],
  ]
  return el(
    'section',
    '',
    heading('Details'),
    el('dl', '', ...rows.map(([k, ...v]) => box('', el('dt', '', k), el('dd', '', ...v)))),
  )
}
async function overviewTab(e, body, seq) {
  const guide = el('section', 'guide', skeleton())
  const readme = el('section', 'readme')
  const extra = box('stack')
  const others = copiesOf(e)
    .filter((c) => c !== e)
    .sort(orders.recent[1])
  const newer = others.find((c) => c.updated > e.updated)
  const aside = el(
    'aside',
    'stack',
    detailsPanel(e),
    others.length > 0 &&
      el(
        'section',
        '',
        heading('Other copies'),
        newer && el('p', 'note', 'A copy with newer commits exists.'),
        ...others.map(copyRow),
      ),
    el(
      'section',
      '',
      heading('Areas and tools'),
      box(
        'chips',
        ...e.domains.map((d) => link(d, to('projects', { domain: d }))),
        ...Object.entries(e.tools).map(([t, path]) => {
          const a = link(t, fileLink(e, path))
          a.title = 'Detected in ' + path
          return a
        }),
      ),
    ),
    extra,
  )
  body.replaceChildren(box('columns', box('stack', guide, readme), aside))
  const about = api('wiki', { project: e.id }).then((w) => {
    if (seq !== view) return
    guide.replaceChildren(...guideParts(e, w))
    if (w.recent.length)
      extra.append(
        el(
          'section',
          '',
          heading('Latest commits', 'All', wikiLink(e, 'commits')),
          box(
            'feed',
            ...w.recent
              .slice(0, 3)
              .map((c) =>
                box('feeditem', el('p', '', c.subject), el('small', '', c.author + ', ' + when(c.day))),
              ),
          ),
        ),
      )
    const related = w.related.map((id) => byId.get(id)).filter(Boolean)
    if (related.length)
      extra.append(
        el(
          'section',
          '',
          heading('Similar projects'),
          ...related.map((r) => {
            const a = link('', wikiLink(r), 'similar')
            a.append(el('b', '', r.title), el('span', '', clip(r.about, 90)))
            return a
          }),
        ),
      )
  })
  about.catch(() => {})
  if (e.readme) {
    readme.append(skeleton())
    try {
      const { parts, more } = await readFile(e, e.readme)
      if (seq !== view) return
      if (!parts.length) return readme.remove()
      const text = parts.map((p) => p.text).join('\n')
      const doc = rendered(text, e.readme, 1, e)
      // The page title already names the project, so drop a README title that repeats it.
      const first = doc.firstElementChild
      if (
        first?.matches('h2') &&
        first.textContent.toLowerCase().replace(/\W|_/g, '') === e.title.toLowerCase().replace(/\W|_/g, '')
      )
        first.remove()
      readme.replaceChildren(
        box('filebar', pathText(e.readme), link('View source', fileLink(e, e.readme), 'more')),
        doc,
      )
      if (more) readme.append(el('p', 'note', 'This README is longer than the indexed preview.'))
      contents(doc, aside)
    } catch {
      if (seq === view) readme.replaceChildren(el('p', 'note', 'The README could not be loaded.'))
    }
  }
  await about
}
function guideParts(e, w) {
  const part = (key) => {
    const s = w.sections[key]
    if (!s?.text) return null
    const source = w.sources[s.ref - 1]
    return [inline(withoutRefs(s.text), e, ''), source && '\u00a0', source && cite(s.ref, e, source)]
  }
  const out = [
    box('heading', el('h2', '', 'Summary'), el('small', '', 'Generated by Gemma from the numbered sources')),
  ]
  const lead = part('overview')
  out.push(
    el('p', 'lead', ...(lead || ['No summary yet. There is little indexed evidence for this project.'])),
  )
  const rows = [
    ['architecture', 'Architecture'],
    ['methods', 'Methods'],
    ['setup', 'Setup'],
  ]
    .map(([k, name]) => [name, part(k)])
    .filter(([, p]) => p)
  if (rows.length)
    out.push(el('dl', 'points', ...rows.map(([name, p]) => box('', el('dt', '', name), el('dd', '', ...p)))))
  if (w.sources.length) {
    out.push(
      box(
        'inlinelist',
        el('b', '', 'Sources'),
        sourceList(w.sources, () => e),
      ),
    )
  }
  const key = [...new Set(w.paths)].filter((p) => p !== e.readme).slice(0, 6)
  if (key.length)
    out.push(
      box(
        'inlinelist',
        el('b', '', 'Key files'),
        box(
          '',
          ...key.map((p) => {
            const a = link('', fileLink(e, p))
            a.append(pathText(p))
            return a
          }),
        ),
      ),
    )
  return out
}
// "On this page" for long READMEs. It stays in view and follows the reader.
function contents(doc, aside) {
  const levels = [...new Set([...doc.querySelectorAll('h2,h3,h4')].map((h) => h.localName))]
    .sort()
    .slice(0, 2)
  if (!levels.length) return
  const heads = [...doc.querySelectorAll(levels.join())]
  const list = heads.length > 16 ? heads.filter((h) => h.localName === levels[0]) : heads
  if (list.length < 3) return
  const nav = el('nav', 'toc', el('h2', '', 'In this README'))
  const items = list.map((h) => {
    const b = btn(
      h.textContent,
      () => {
        h.tabIndex = -1
        h.scrollIntoView()
        h.focus({ preventScroll: true })
      },
      h.localName === levels[1] ? 'sub' : '',
    )
    nav.append(b)
    return b
  })
  aside.append(nav)
  const follow = new IntersectionObserver(
    () => {
      const at = list.findLastIndex((h) => h.getBoundingClientRect().top < 140)
      items.forEach((b, i) => b.toggleAttribute('data-on', i === Math.max(0, at)))
    },
    { rootMargin: '-138px 0px 0px 0px' },
  )
  list.forEach((h) => follow.observe(h))
}
function filesTab(e, body) {
  const input = el('input')
  input.type = 'search'
  input.id = 'filter'
  input.maxLength = 500
  input.placeholder = 'Filter by path, such as config or .py'
  input.setAttribute('aria-label', 'Filter files by path')
  input.value = params.get('in') || ''
  const folders = box('chips')
  const out = box('filelist')
  let turn = 0
  async function load() {
    const mine = ++turn
    folders
      .querySelectorAll('button')
      .forEach((b) => b.setAttribute('aria-pressed', String(b.value === input.value)))
    // Keep the filter in the URL so Back returns to it.
    history.replaceState(history.state, '', wikiLink(e, 'files', { in: input.value }))
    try {
      const { files, more } = await api('files', { project: e.id, q: input.value })
      if (mine !== turn) return
      const groups = groupBy(
        files.map((f) => f.path),
        (p) => p.slice(0, p.lastIndexOf('/') + 1),
      )
      out.replaceChildren(
        el(
          'p',
          'note',
          !files.length
            ? 'No matching files.'
            : more
              ? 'First 100 files. Type part of a path to narrow the list.'
              : plural(files.length, 'file'),
        ),
        ...[...groups]
          .sort(([a], [b]) => a.localeCompare(b))
          .map(([dir, all]) =>
            el(
              'section',
              '',
              el('h2', '', dir || 'Top level'),
              box('keyfiles', ...all.map((p) => link(p.slice(dir.length), fileLink(e, p)))),
            ),
          ),
      )
    } catch (error) {
      if (mine === turn) out.replaceChildren(el('p', 'note', error.message))
    }
    if (visit.y && mine === 1) window.scrollTo(0, visit.y)
  }
  let timer
  input.oninput = () => {
    clearTimeout(timer)
    timer = setTimeout(load, 120)
  }
  for (const [dir, n] of e.folders) {
    const b = btn(
      dir,
      () => {
        input.value = input.value === dir ? '' : dir
        load()
      },
      '',
    )
    b.value = dir
    b.append(el('small', '', fmt(n)))
    folders.append(b)
  }
  body.replaceChildren(box('filterbar', input, folders), out)
  return load()
}
async function filePage(e, body, seq) {
  const path = params.get('path')
  const crumbs = box('crumbs', link('Files', wikiLink(e, 'files')))
  const steps = path.split('/')
  steps
    .slice(0, -1)
    .forEach((name, i) =>
      crumbs.append(
        el('span', '', '/'),
        link(name, wikiLink(e, 'files', { in: steps.slice(0, i + 1).join('/') + '/' })),
      ),
    )
  crumbs.append(el('span', '', '/'), el('b', '', steps.at(-1)))
  body.replaceChildren(crumbs, skeleton())
  const { parts, more } = await readFile(e, path)
  if (seq !== view) return
  const out = box('file')
  const line = +params.get('line')
  if (!parts.length) out.append(empty('Nothing to show', 'This file has no extractable text.'))
  if (isMarkdown(path)) out.append(markdown(parts.map((p) => p.text).join('\n'), e, path))
  else
    for (const p of parts) {
      if (p.part) out.append(el('h2', '', p.part))
      const start = p.part ? 1 : firstLine(p.text, p.first, p.end)
      out.append(
        isProse(path) && !p.part
          ? el('pre', 'plaintext', p.text)
          : codeBlock(p.text, {
              path: path.replace(/\.ipynb$/, '.py'),
              start,
              hit: line && start ? line - start : -1,
            }),
      )
    }
  const target = out.querySelector('.hit')
  if (more)
    out.append(
      el(
        'p',
        'note',
        line > 1 && !target
          ? `Line ${line} is past the part of this file shown here. Search for it above to read that section.`
          : 'Only the first part of this file is shown. Search above to find later sections.',
      ),
    )
  body.replaceChildren(crumbs, out)
  if (target && !visit.y) target.scrollIntoView({ block: 'center' })
}

// Search box: jump straight to a project, search everything, or ask the local model.
let options = [],
  active = -1
const scopeId = () => project?.id || +params.get('project') || 0
function searchHref(q, more = {}) {
  if (project) return to('projects', { q, project: project.id, ...more })
  return page === 'projects' || page === 'activity' ? refine({ q, ...more }) : to('projects', { q, ...more })
}
function rank(e, q) {
  const name = e.title.toLowerCase()
  if (name === q) return 5
  if (name.startsWith(q)) return 4
  if (new RegExp('[^a-z0-9]' + q.replace(/[^\w]/g, '\\$&')).test(name)) return 3
  if (name.includes(q)) return 2
  if (name.replace(/[^a-z0-9]/g, '').includes(q.replace(/[^a-z0-9]/g, '') || ' ')) return 1.5
  return e.place.toLowerCase().includes(q) ? 1 : 0
}
function suggest() {
  const q = $('q').value.trim()
  const low = q.toLowerCase()
  const list = $('suggest')
  options = []
  active = -1
  list.replaceChildren()
  const group = (title) => list.append(el('div', 'group', title))
  const option = (href, name, ...content) => {
    const a = link('', href)
    a.append(icon(name), ...content)
    a.id = 'option' + options.length
    a.setAttribute('role', 'option')
    a.tabIndex = -1
    a.onclick = () => closeSuggest()
    options.push(a)
    list.append(a)
  }
  const projectOption = (e, name) =>
    option(
      wikiLink(e),
      name,
      el('b', '', q ? marked(e.title, [low.replace(/[\\^$.*+?()[\]{}|/]/g, '\\$&')]) : e.title),
      el('small', '', e.place),
    )
  if (q) {
    if (!scopeId()) {
      const found = [...copies.values()]
        .map((all) => all.reduce((a, b) => (b.updated > a.updated ? b : a)))
        .map((e) => [rank(e, low), e])
        .filter(([score]) => score)
        .sort((a, b) => b[0] - a[0] || b[1].updated.localeCompare(a[1].updated))
        .slice(0, 6)
      if (found.length) group('Go to project')
      for (const [, e] of found) projectOption(e, e.domains[0])
    }
    group(scopeId() ? 'In ' + byId.get(scopeId()).title : 'Search')
    option(searchHref(q), 'search', el('span', '', 'Search for ', el('b', '', q)), el('kbd', '', 'Enter'))
    option(searchHref(q, { ask: 1 }), 'spark', el('span', '', `Ask ${ui.assistant} `, el('b', '', q)))
    if (ui.research)
      option(
        searchHref(q, { ask: 'deep' }),
        'deep',
        el('span', '', 'Deep research ', el('b', '', q)),
        el('small', 'time', 'a few minutes'),
      )
  } else if (!scopeId()) {
    const recent = (store.get('summer.recent') || '')
      .split(',')
      .map((uid) => entries.find((e) => e.uid === uid))
      .filter(Boolean)
    if (recent.length) group('Recently viewed')
    for (const e of recent) projectOption(e, 'recent')
    const suggestions = ui.examples || []
    if (suggestions.length) {
      group('Try')
      for (const q of suggestions) option(to('projects', { q }), 'search', el('span', '', q))
    }
  }
  const show = options.length > 0
  list.hidden = !show
  $('q').setAttribute('aria-expanded', String(show))
  $('q').removeAttribute('aria-activedescendant')
}
function closeSuggest() {
  $('suggest').hidden = true
  $('q').setAttribute('aria-expanded', 'false')
  $('q').removeAttribute('aria-activedescendant')
  active = -1
}
function moveActive(step) {
  if ($('suggest').hidden) suggest()
  if (!options.length) return
  options[active]?.removeAttribute('aria-selected')
  active = active < 0 && step < 0 ? options.length - 1 : (active + step + options.length) % options.length
  options[active].setAttribute('aria-selected', 'true')
  options[active].scrollIntoView({ block: 'nearest' })
  $('q').setAttribute('aria-activedescendant', options[active].id)
}
function setupFinder() {
  const input = $('q')
  input.onfocus = () => input.matches(':focus-visible') && suggest()
  input.onclick = () => $('suggest').hidden && suggest()
  input.oninput = suggest
  input.onblur = closeSuggest
  $('suggest').onpointerdown = (event) => event.preventDefault()
  input.onkeydown = (event) => {
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault()
      moveActive(event.key === 'ArrowDown' ? 1 : -1)
    } else if (event.key === 'Escape' && !$('suggest').hidden) {
      event.preventDefault()
      closeSuggest()
    } else if (event.key === 'Backspace' && !input.value && !$('scope').hidden) {
      go($('scope').getAttribute('href'))
    }
  }
  $('finder').onsubmit = (event) => {
    event.preventDefault()
    const choice = options[active]?.getAttribute('href')
    const q = input.value.trim()
    leaving = true
    input.blur()
    go(choice || (q || page === 'projects' || page === 'activity' ? searchHref(q) : to('projects')))
  }
  $('ask').onclick = () => {
    const q = input.value.trim()
    if (q) {
      leaving = true
      return go(searchHref(q, { ask: 1 }))
    }
    input.focus()
    $('status').textContent = `Type a question first, then choose Ask ${ui.assistant}.`
  }
  document.addEventListener('keydown', (event) => {
    const slash =
      event.key === '/' &&
      !event.ctrlKey &&
      !event.metaKey &&
      !event.altKey &&
      !event.target.matches('input,select,textarea')
    const palette = event.key.toLowerCase() === 'k' && (event.ctrlKey || event.metaKey)
    if ((!slash && !palette) || $('dialog').open) return
    event.preventDefault()
    input.focus()
    input.select()
  })
}
function placeFinder() {
  const slot = $(page === 'home' ? 'heroslot' : 'headslot')
  const input = $('q')
  if ($('finder').parentNode !== slot) slot.append($('finder'))
  const scoped = byId.get(scopeId())
  input.value = params.get('q') || ''
  input.placeholder = scoped
    ? 'Search this project (path:, ext:, author:)'
    : 'Search or ask a question (repo:, path:, ext:, author:)'
  $('scope').hidden = !scoped
  if (scoped) {
    $('scope').href = project ? to('projects') : refine({ project: '' })
    $('scope').replaceChildren(el('span', '', scoped.title), icon('close'))
    $('scope').setAttribute('aria-label', 'Search everywhere instead of ' + scoped.title)
  }
}

function terrain() {
  const height = (x, z) => {
    const a = (x - 390 + z * 0.44) / 96
    const b = (x - 188 - z * 0.42) / 92
    return (
      153 +
      z * 0.62 -
      121 * Math.exp(-a * a - ((z - 12) / 84) ** 2) -
      63 * Math.exp(-b * b - ((z - 23) / 70) ** 2) -
      38 * Math.exp(-(((x - 555 + z * 0.3) / 87) ** 2)) +
      Math.sin(x * 0.038 + z * 0.035) * 5 +
      Math.sin(x * 0.081 - z * 0.018) * 2.2
    )
  }
  let out = ''
  for (let z = -25; z <= 105; z += 5) {
    const points = []
    for (let x = 0; x <= 650; x += 5) points.push(x + ',' + height(x, z).toFixed(1))
    out += `<path d="M${points.join('L')}L650 235H0Z"/>`
  }
  $('terrain').innerHTML = out
}

async function render() {
  const seq = ++view
  research?.abort()
  if ($('dialog').open) $('dialog').close()
  const host = $('content')
  const moved = leaving || host.contains(document.activeElement)
  leaving = false
  enter()
  const [path, query] = location.hash.slice(1).split('?')
  const [name, uid, section] = path.split('/')
  page = ['projects', 'activity', 'wiki'].includes(name) ? name : 'home'
  params = new URLSearchParams(query)
  if (page === 'activity') params.set('mode', 'history')
  project = page === 'wiki' ? entries.find((e) => e.uid === uid) : null
  tab = tabs[section] ? section : ''
  $('status').textContent = ''
  $('hero').hidden = page !== 'home'
  document.body.dataset.page = page
  placeFinder()
  const activity = page !== 'wiki' && params.get('mode') === 'history' && !params.get('project')
  const here = page === 'home' ? '#home' : activity ? '#activity' : '#projects'
  document.querySelectorAll('header nav a').forEach((a) => {
    if (a.hash === here) a.setAttribute('aria-current', 'page')
    else a.removeAttribute('aria-current')
  })
  const title = project
    ? project.title + (tab && ' ' + tabs[tab].toLowerCase())
    : params.get('q') || { '#activity': 'Activity', '#projects': 'Projects' }[here]
  const site = ui.name || 'Summer'
  document.title = title ? `${title} · ${site}` : `${site} · Project Explorer`
  window.scrollTo(0, 0)
  try {
    await (page === 'home' ? home(seq) : page === 'wiki' ? projectPage(project, seq) : searchPage(seq))
  } catch (error) {
    if (seq !== view) return
    host.replaceChildren(
      empty(
        'This page could not load',
        error.message,
        btn('Reload', () => location.reload()),
        link('All projects', to('projects'), 'action'),
      ),
    )
  }
  if (seq !== view) return
  if (visit.y) window.scrollTo(0, visit.y)
  // Following a link removes the element that had focus, so move focus to the new title.
  if (moved && document.activeElement === document.body)
    (page === 'home' ? $('hero') : host).querySelector('h1')?.focus({ preventScroll: true })
}

// Load a project's page data as soon as someone points at a link to it.
function prefetch(event) {
  const uid = event.target.closest?.('a[href^="#wiki/"]')?.hash.slice(6).split(/[/?]/)[0]
  const e = uid && entries.find((e) => e.uid === uid)
  if (!e) return
  clearTimeout(prefetch.timer)
  prefetch.timer = setTimeout(
    () => {
      api('wiki', { project: e.id }).catch(() => {})
      if (e.readme) api('files', { project: e.id, path: e.readme }).catch(() => {})
    },
    event.type === 'pointerover' ? 90 : 0,
  )
}

document.addEventListener('DOMContentLoaded', async () => {
  applyLook()
  document.querySelectorAll('[data-icon]').forEach((x) => x.append(icon(x.dataset.icon)))
  terrain()
  setupFinder()
  $('theme').onclick = () => {
    store.set('summer.theme', root.dataset.theme === 'dark' ? 'light' : 'dark')
    applyLook()
  }
  $('typeSize').onclick = () => {
    store.set('summer.largeText', String(root.dataset.size !== 'large'))
    applyLook()
  }
  $('skip').onclick = () => {
    const target = $('content').querySelector('h1,h2')
    if (!target) return
    target.tabIndex = -1
    target.focus()
  }
  $('close').onclick = () => $('dialog').close()
  $('dialog').onclick = (event) => event.target === $('dialog') && $('dialog').close()
  document.addEventListener('pointerover', prefetch)
  document.addEventListener('pointerdown', prefetch)
  window.addEventListener('hashchange', render)

  const show = () => {
    $('counts').textContent =
      `${plural(copies.size, 'project')}, ${fmt(counts.files)} files and ${fmt(counts.commits)} commits, all searchable`
    $('foot').textContent =
      'Indexed ' + new Date(stamp * 1000).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' })
    render()
  }
  // Show the last catalog at once, then replace it if the index has changed.
  const saved = store.get('summer.catalog', 'sessionStorage')
  ready = send('catalog').then((data) => {
    for (const e of data.entries) if (e.summary) e.preview = ''
    const text = JSON.stringify(data)
    if (text === saved) return
    store.set('summer.catalog', text, 'sessionStorage')
    adopt(data)
    cache.clear()
    show()
  })
  if (saved) {
    adopt(JSON.parse(saved))
    show()
  }
  ready.catch((error) => {
    if (!saved)
      $('content').replaceChildren(
        empty(
          'The index is unavailable',
          error.message,
          btn('Reload', () => location.reload()),
        ),
      )
  })
})
