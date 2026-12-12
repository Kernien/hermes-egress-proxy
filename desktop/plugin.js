import { Button, Popover, PopoverContent, PopoverTrigger, host, ROUTES_AREA } from '@hermes/plugin-sdk'
import { useCallback, useEffect, useState } from 'react'
import { jsx, jsxs } from 'react/jsx-runtime'

const I18N = {
  en: {
    pluginName: 'Hermes Egress Proxy',
    status: {
      reachable: 'Provider proxy reachable',
      disabled: 'Provider proxy disabled',
      invalid: 'Provider proxy invalid',
      unreachable: 'Provider proxy unavailable'
    },
    helper: {
      starting: 'Redirect helper starting',
      active: 'Redirect helper active · IPv4/TCP',
      degraded: 'Redirect helper degraded',
      error: 'Redirect helper error',
      inactive: 'Redirect helper inactive',
      unavailable: 'Redirect helper unavailable',
      updateRequired: 'Redirect helper update required'
    },
    providerTitle: 'Provider transport',
    providerScope: 'Supported model paths only · proxy-only mode',
    activeProxy: 'Active proxy',
    noProfiles: 'No proxy profile configured',
    noProfilesLong: 'No proxy profiles configured',
    saving: 'Saving…',
    active: 'Active',
    use: 'Use',
    manageProxies: 'Manage proxies',
    disableProxy: 'Disable proxy',
    disabling: 'Disabling…',
    restartRequired: 'Gateway restart required to apply proxy changes.',
    helperTitle: 'Windows helper',
    helperScope: 'Hermes process tree · IPv4/TCP · Administrator required',
    helperNotConfigured: 'Helper download is not configured for this build',
    stopHelper: 'Stop helper',
    downloadHelper: 'Download helper',
    updateHelper: 'Update helper',
    enableHelper: 'Enable helper',
    working: 'Working…',
    probeNotice: 'Probe status is not proof that every route is protected.',
    openStatus: 'Open Hermes Egress Proxy status',
    releasePrefix: 'Release',
    actionFailed: 'Action failed. Check gateway status and proxy settings.',
    manageSubtitle: 'Manage named proxy profiles. Credentials are protected and are not shown here.',
    profilesTitle: 'Proxy profiles',
    testConnection: 'Test connection',
    testing: 'Testing…',
    delete: 'Delete',
    deleting: 'Deleting…',
    addProfileTitle: 'Add proxy profile',
    nameLabel: 'Profile name',
    namePlaceholder: 'Office',
    urlLabel: 'Proxy URL (no credentials)',
    urlPlaceholder: 'socks5://proxy.example:1080',
    addProfile: 'Add profile',
    adding: 'Adding…',
    credentialsHint: 'Use Settings → Plugins to edit protected credentials (MODEL_PROXY_CREDENTIALS).',
    backHint: 'Proxy credentials are never stored in config.yaml or shown in this UI.'
  },
  ru: {
    pluginName: 'Hermes Egress Proxy',
    status: {
      reachable: 'Прокси провайдера доступен',
      disabled: 'Прокси провайдера отключён',
      invalid: 'Некорректная настройка прокси',
      unreachable: 'Прокси провайдера недоступен'
    },
    helper: {
      starting: 'Помощник перенаправления запускается',
      active: 'Помощник активен · IPv4/TCP',
      degraded: 'Помощник в состоянии деградации',
      error: 'Ошибка помощника перенаправления',
      inactive: 'Помощник не запущен',
      unavailable: 'Помощник недоступен',
      updateRequired: 'Требуется обновление помощника'
    },
    providerTitle: 'Транспорт провайдера',
    providerScope: 'Только поддерживаемые пути моделей · режим только через прокси',
    activeProxy: 'Активный прокси',
    noProfiles: 'Профили прокси не настроены',
    noProfilesLong: 'Нет настроенных профилей прокси',
    saving: 'Сохранение…',
    active: 'Активен',
    use: 'Выбрать',
    manageProxies: 'Управление прокси',
    disableProxy: 'Отключить прокси',
    disabling: 'Отключение…',
    restartRequired: 'Для применения изменений прокси требуется перезапуск Gateway.',
    helperTitle: 'Windows-помощник',
    helperScope: 'Дерево процессов Hermes · IPv4/TCP · нужны права администратора',
    helperNotConfigured: 'Загрузка помощника не настроена для этой сборки',
    stopHelper: 'Остановить помощник',
    downloadHelper: 'Скачать помощник',
    updateHelper: 'Обновить помощник',
    enableHelper: 'Включить помощник',
    working: 'Выполняется…',
    probeNotice: 'Успешная проверка не гарантирует, что весь трафик идёт через прокси.',
    openStatus: 'Открыть статус Hermes Egress Proxy',
    releasePrefix: 'Релиз',
    actionFailed: 'Не удалось выполнить действие. Проверьте состояние Gateway и настройки прокси.',
    manageSubtitle: 'Управление именованными профилями прокси. Учётные данные защищены и здесь не отображаются.',
    profilesTitle: 'Профили прокси',
    testConnection: 'Проверить соединение',
    testing: 'Проверка…',
    delete: 'Удалить',
    deleting: 'Удаление…',
    addProfileTitle: 'Добавить профиль прокси',
    nameLabel: 'Название профиля',
    namePlaceholder: 'Офис',
    urlLabel: 'Адрес прокси (без логина и пароля)',
    urlPlaceholder: 'socks5://proxy.example:1080',
    addProfile: 'Добавить профиль',
    adding: 'Добавление…',
    credentialsHint: 'Для редактирования защищённых учётных данных (MODEL_PROXY_CREDENTIALS) откройте Настройки → Плагины.',
    backHint: 'Учётные данные прокси никогда не сохраняются в config.yaml и не отображаются в интерфейсе.'
  }
}

function getStrings() {
  try {
    const lang = (typeof document !== 'undefined' && document.documentElement?.lang)
      || (typeof navigator !== 'undefined' && navigator.language)
      || 'en'
    return String(lang).toLowerCase().startsWith('ru') ? I18N.ru : I18N.en
  } catch {
    return I18N.en
  }
}

const STATE_CLASS = {
  reachable: 'bg-green-500', active: 'bg-green-500', starting: 'bg-yellow-500',
  degraded: 'bg-yellow-500', unreachable: 'bg-yellow-500', invalid: 'bg-yellow-500',
  error: 'bg-yellow-500', disabled: 'bg-destructive', inactive: 'bg-destructive',
  unavailable: 'bg-yellow-500'
}

const STATE_TONE = {
  reachable: { border: 'border-l-green-400', surface: 'bg-green-500/10', text: 'text-green-400', borderColor: '#4ade80', surfaceColor: 'rgba(34, 197, 94, 0.12)', textColor: '#4ade80' },
  active: { border: 'border-l-green-400', surface: 'bg-green-500/10', text: 'text-green-400', borderColor: '#4ade80', surfaceColor: 'rgba(34, 197, 94, 0.12)', textColor: '#4ade80' },
  starting: { border: 'border-l-yellow-400', surface: 'bg-yellow-500/10', text: 'text-yellow-400', borderColor: '#facc15', surfaceColor: 'rgba(234, 179, 8, 0.12)', textColor: '#facc15' },
  degraded: { border: 'border-l-yellow-400', surface: 'bg-yellow-500/10', text: 'text-yellow-400', borderColor: '#facc15', surfaceColor: 'rgba(234, 179, 8, 0.12)', textColor: '#facc15' },
  unreachable: { border: 'border-l-yellow-400', surface: 'bg-yellow-500/10', text: 'text-yellow-400', borderColor: '#facc15', surfaceColor: 'rgba(234, 179, 8, 0.12)', textColor: '#facc15' },
  invalid: { border: 'border-l-yellow-400', surface: 'bg-yellow-500/10', text: 'text-yellow-400', borderColor: '#facc15', surfaceColor: 'rgba(234, 179, 8, 0.12)', textColor: '#facc15' },
  error: { border: 'border-l-yellow-400', surface: 'bg-yellow-500/10', text: 'text-yellow-400', borderColor: '#facc15', surfaceColor: 'rgba(234, 179, 8, 0.12)', textColor: '#facc15' },
  disabled: { border: 'border-l-red-400', surface: 'bg-red-500/10', text: 'text-red-400', borderColor: '#f87171', surfaceColor: 'rgba(239, 68, 68, 0.12)', textColor: '#f87171' },
  inactive: { border: 'border-l-red-400', surface: 'bg-red-500/10', text: 'text-red-400', borderColor: '#f87171', surfaceColor: 'rgba(239, 68, 68, 0.12)', textColor: '#f87171' },
  unavailable: { border: 'border-l-yellow-400', surface: 'bg-yellow-500/10', text: 'text-yellow-400', borderColor: '#facc15', surfaceColor: 'rgba(234, 179, 8, 0.12)', textColor: '#facc15' }
}

const ACTION_CLASS = 'border border-foreground/30 hover:border-foreground hover:bg-muted/40'
const DANGER_CLASS = 'border border-red-400/70 text-red-400 hover:border-red-300 hover:bg-red-500/10'
const INPUT_CLASS = 'w-full rounded border border-border bg-background px-2.5 py-1.5 text-sm outline-none focus:border-foreground/60'

function Dot({ state }) {
  return jsx('span', {
    'aria-hidden': 'true',
    className: `inline-block size-1.5 shrink-0 rounded-full ${STATE_CLASS[state] ?? STATE_CLASS.unavailable}`
  })
}

function ProxyProfiles({ t, profiles, activeProfile, onSelectProfile, selectingProfile }) {
  if (!profiles?.length) return jsx('div', { className: 'text-[0.6875rem] text-muted-foreground', children: t.noProfiles })
  return jsxs('div', { className: 'space-y-1', children: [
    jsx('div', { className: 'text-[0.6875rem] text-muted-foreground', children: t.activeProxy }),
    ...profiles.map(profile => jsx('div', {
      key: profile.id,
      className: 'flex items-center justify-between gap-2',
      children: [
        jsx('span', { className: `rounded px-1.5 py-1 text-xs ${profile.id === activeProfile ? 'bg-muted font-medium' : 'text-muted-foreground'}`, children: profile.name }),
        jsx(Button, {
          variant: 'ghost',
          size: 'micro',
          disabled: selectingProfile !== null,
          className: ACTION_CLASS,
          'aria-pressed': profile.id === activeProfile,
          onClick: () => onSelectProfile(profile.id),
          children: selectingProfile === profile.id ? t.saving : profile.id === activeProfile ? t.active : t.use
        })
      ]
    }))
  ] })
}

function ProxyManagePage({ ctx }) {
  const t = getStrings()
  const [profiles, setProfiles] = useState([])
  const [activeProfile, setActiveProfile] = useState(null)
  const [status, setStatus] = useState(null)
  const [testing, setTesting] = useState(false)
  const [busyId, setBusyId] = useState(null)
  const [disabling, setDisabling] = useState(false)
  const [adding, setAdding] = useState(false)
  const [name, setName] = useState('')
  const [url, setUrl] = useState('')
  const [restartRequired, setRestartRequired] = useState(false)
  const [errorMessage, setErrorMessage] = useState('')

  const refresh = useCallback(async () => {
    setTesting(true)
    try {
      const [profileResult, statusResult] = await Promise.all([
        ctx.rest('/proxies', { timeoutMs: 12000 }),
        ctx.rest('/status', { timeoutMs: 12000 })
      ])
      setProfiles(profileResult.profiles ?? [])
      setActiveProfile(profileResult.active_profile ?? null)
      setStatus(statusResult)
      if (statusResult && 'restart_required' in statusResult) {
        setRestartRequired(Boolean(statusResult.restart_required))
      }
    } catch {
      setStatus({ status: 'unreachable' })
    } finally {
      setTesting(false)
    }
  }, [ctx])

  useEffect(() => {
    void refresh()
  }, [refresh])

  const handleSelect = async (profileId) => {
    setBusyId(profileId)
    setErrorMessage('')
    try {
      const result = await ctx.rest('/proxies/select', { method: 'POST', body: { profile_id: profileId }, timeoutMs: 12000 })
      setActiveProfile(result.active_profile ?? profileId)
      setRestartRequired(Boolean(result.restart_required))
      const nextStatus = await ctx.rest('/status', { timeoutMs: 12000 })
      setStatus(nextStatus)
    } catch {
      setErrorMessage(t.actionFailed)
    } finally {
      setBusyId(null)
    }
  }

  const handleDelete = async (profileId) => {
    setBusyId(profileId)
    setErrorMessage('')
    try {
      const result = await ctx.rest(`/proxies/${encodeURIComponent(profileId)}`, { method: 'DELETE', timeoutMs: 12000 })
      setProfiles(result.profiles ?? [])
      setActiveProfile(result.active_profile ?? null)
      setRestartRequired(Boolean(result.restart_required))
      const nextStatus = await ctx.rest('/status', { timeoutMs: 12000 })
      setStatus(nextStatus)
    } catch {
      setErrorMessage(t.actionFailed)
    } finally {
      setBusyId(null)
    }
  }

  const handleDisable = async () => {
    setDisabling(true)
    setErrorMessage('')
    try {
      const result = await ctx.rest('/proxies/disable', { method: 'POST', timeoutMs: 12000 })
      setActiveProfile(null)
      setStatus({ status: 'disabled' })
      setRestartRequired(Boolean(result.restart_required))
    } catch {
      setErrorMessage(t.actionFailed)
    } finally {
      setDisabling(false)
    }
  }

  const handleAdd = async (event) => {
    event.preventDefault()
    if (!name.trim() || !url.trim() || adding) return
    setAdding(true)
    setErrorMessage('')
    try {
      const result = await ctx.rest('/proxies', {
        method: 'POST',
        body: { name: name.trim(), url: url.trim() },
        timeoutMs: 12000
      })
      setProfiles(result.profiles ?? [])
      setActiveProfile(result.active_profile ?? null)
      setRestartRequired(prev => prev || Boolean(result.restart_required))
      setName('')
      setUrl('')
      const nextStatus = await ctx.rest('/status', { timeoutMs: 12000 })
      setStatus(nextStatus)
    } catch {
      setErrorMessage(t.actionFailed)
    } finally {
      setAdding(false)
    }
  }

  const state = status?.status ?? 'unreachable'
  const tone = STATE_TONE[state] ?? STATE_TONE.unreachable
  const country = status?.country_code ? ` · ${status.country_code}` : ''
  const latency = status?.latency_ms == null ? '' : ` · ${status.latency_ms} ms`

  return jsxs('div', { className: 'mx-auto max-w-2xl space-y-4 p-6', children: [
    jsx('h1', { className: 'text-xl font-semibold', children: t.pluginName }),
    jsx('p', { className: 'text-sm text-muted-foreground', children: t.manageSubtitle }),
    jsxs('div', {
      className: `flex flex-wrap items-center justify-between gap-2 rounded border border-border border-l-2 p-4 ${tone.border} ${tone.surface}`,
      style: { borderLeftColor: tone.borderColor, backgroundColor: tone.surfaceColor },
      children: [
        jsxs('div', { className: 'space-y-0.5', children: [
          jsxs('div', { className: `flex items-center gap-2 text-sm font-medium ${tone.text}`, style: { color: tone.textColor }, children: [
            jsx(Dot, { state }),
            jsx('span', { children: `${t.status[state] ?? t.status.unreachable}${country}${latency}` })
          ] }),
          jsx('div', { className: 'text-xs text-muted-foreground', children: t.providerScope })
        ] }),
        jsxs('div', { className: 'flex flex-wrap gap-2', children: [
          jsx(Button, { variant: 'ghost', size: 'micro', className: ACTION_CLASS, disabled: testing, onClick: () => void refresh(), children: testing ? t.testing : t.testConnection }),
          state !== 'disabled' ? jsx(Button, { variant: 'ghost', size: 'micro', className: DANGER_CLASS, disabled: disabling, onClick: handleDisable, children: disabling ? t.disabling : t.disableProxy }) : null
        ] })
      ]
    }),
    restartRequired ? jsx('div', { className: 'rounded border border-yellow-400/50 bg-yellow-500/10 px-3 py-2 text-xs text-yellow-400', children: t.restartRequired }) : null,
    errorMessage ? jsx('div', { className: 'rounded border border-red-400/50 bg-red-500/10 px-3 py-2 text-xs text-red-400', children: errorMessage }) : null,
    jsxs('div', { className: 'space-y-2 rounded border border-border p-4', children: [
      jsx('div', { className: 'font-medium', children: t.profilesTitle }),
      profiles.length ? profiles.map(profile => jsxs('div', {
        className: 'flex flex-wrap items-center justify-between gap-2 rounded border border-border px-3 py-2 text-sm',
        children: [
          jsxs('div', { className: 'min-w-0', children: [
            jsx('div', { className: profile.id === activeProfile ? 'font-medium' : '', children: profile.name }),
            jsx('div', { className: 'truncate text-xs text-muted-foreground', children: profile.url })
          ] }),
          jsxs('div', { className: 'flex items-center gap-1.5', children: [
            jsx(Button, {
              variant: 'ghost',
              size: 'micro',
              className: ACTION_CLASS,
              disabled: busyId !== null,
              'aria-pressed': profile.id === activeProfile,
              onClick: () => handleSelect(profile.id),
              children: busyId === profile.id ? t.saving : profile.id === activeProfile ? t.active : t.use
            }),
            jsx(Button, {
              variant: 'ghost',
              size: 'micro',
              className: DANGER_CLASS,
              disabled: busyId !== null,
              onClick: () => handleDelete(profile.id),
              children: busyId === profile.id ? t.deleting : t.delete
            })
          ] })
        ]
      }, profile.id)) : jsx('div', { className: 'text-sm text-muted-foreground', children: t.noProfilesLong })
    ] }),
    jsxs('form', {
      onSubmit: handleAdd,
      className: 'space-y-3 rounded border border-border p-4',
      children: [
        jsx('div', { className: 'font-medium', children: t.addProfileTitle }),
        jsxs('div', { className: 'grid gap-2 sm:grid-cols-2', children: [
          jsxs('label', { className: 'space-y-1 text-xs text-muted-foreground', children: [
            jsx('span', { children: t.nameLabel }),
            jsx('input', { className: INPUT_CLASS, value: name, onChange: e => setName(e.target.value), placeholder: t.namePlaceholder, required: true })
          ] }),
          jsxs('label', { className: 'space-y-1 text-xs text-muted-foreground', children: [
            jsx('span', { children: t.urlLabel }),
            jsx('input', { className: INPUT_CLASS, value: url, onChange: e => setUrl(e.target.value), placeholder: t.urlPlaceholder, required: true })
          ] })
        ] }),
        jsx(Button, { type: 'submit', variant: 'ghost', size: 'micro', className: ACTION_CLASS, disabled: adding || !name.trim() || !url.trim(), children: adding ? t.adding : t.addProfile })
      ]
    }),
    jsx('div', { className: 'text-xs text-muted-foreground', children: t.credentialsHint }),
    jsx('div', { className: 'text-xs text-muted-foreground', children: t.backHint })
  ] })
}

function ProxyPanel({ t, status, helper, release, profiles, activeProfile, helperBusy, proxyBusy, selectingProfile, restartRequired, actionError, onSelectProfile, onManage, onDisableProxy, onToggleHelper }) {
  const state = status?.status ?? 'unreachable'
  const country = status?.country_code ? ` · ${status.country_code}` : ''
  const latency = status?.latency_ms == null ? '' : ` · ${status.latency_ms} ms`
  const helperState = helper?.status ?? 'unavailable'
  const helperActive = helperState === 'active' || helperState === 'starting'
  const updateRequired = helperState === 'unavailable' && helper?.reason === 'helper update required'
  const action = helperActive ? t.stopHelper : updateRequired ? t.updateHelper : helperState === 'unavailable' ? t.downloadHelper : t.enableHelper
  const helperText = updateRequired ? t.helper.updateRequired : (t.helper[helperState] ?? t.helper.unavailable)
  const providerTone = STATE_TONE[state] ?? STATE_TONE.unreachable
  const helperTone = STATE_TONE[helperState] ?? STATE_TONE.unavailable
  return jsxs('div', { className: 'min-w-64 space-y-0', children: [
    jsxs('div', { className: `space-y-1.5 border-l-2 p-2 ${providerTone.border} ${providerTone.surface}`, style: { borderLeftColor: providerTone.borderColor, backgroundColor: providerTone.surfaceColor }, children: [
      jsxs('div', { className: `flex items-center gap-2 font-medium ${providerTone.text}`, style: { color: providerTone.textColor }, children: [jsx(Dot, { state }), jsx('span', { children: t.providerTitle })] }),
      jsx('div', { className: 'text-xs text-muted-foreground', children: `${t.status[state] ?? t.status.unreachable}${country}${latency}` }),
      jsx('div', { className: 'text-[0.6875rem] text-muted-foreground', children: t.providerScope }),
      jsx(ProxyProfiles, { t, profiles, activeProfile, onSelectProfile, selectingProfile }),
      restartRequired ? jsx('div', { className: 'text-[0.6875rem] text-muted-foreground', children: t.restartRequired }) : null,
      actionError ? jsx('div', { className: 'text-[0.6875rem] text-red-400', children: actionError }) : null,
      jsxs('div', { className: 'flex flex-wrap gap-1.5', children: [
        jsx(Button, { variant: 'ghost', size: 'micro', className: ACTION_CLASS, 'aria-label': t.manageProxies, onClick: onManage, children: t.manageProxies }),
        state !== 'disabled' ? jsx(Button, { variant: 'ghost', size: 'micro', className: DANGER_CLASS, disabled: proxyBusy, onClick: onDisableProxy, children: proxyBusy ? t.disabling : t.disableProxy }) : null
      ] })
    ] }),
    jsxs('div', { className: `space-y-1.5 border-t border-border border-l-2 p-2 ${helperTone.border} ${helperTone.surface}`, style: { borderLeftColor: helperTone.borderColor, backgroundColor: helperTone.surfaceColor }, children: [
      jsxs('div', { className: `flex items-center gap-2 font-medium ${helperTone.text}`, style: { color: helperTone.textColor }, children: [jsx(Dot, { state: helperState }), jsx('span', { children: t.helperTitle })] }),
      jsx('div', { className: 'text-xs text-muted-foreground', children: helperText }),
      jsx('div', { className: 'text-[0.6875rem] text-muted-foreground', children: t.helperScope }),
      release?.status === 'available' ? jsx('div', { className: 'text-[0.6875rem] text-muted-foreground', children: `${t.releasePrefix} ${release.version} · ${release.filename}` }) : null,
      release?.status === 'unavailable' ? jsx('div', { className: 'text-[0.6875rem] text-muted-foreground', children: t.helperNotConfigured }) : null,
      jsx(Button, { variant: 'ghost', size: 'micro', className: ACTION_CLASS, disabled: helperBusy || (helperState === 'unavailable' && release?.status !== 'available'), onClick: onToggleHelper, children: helperBusy ? t.working : action })
    ] }),
    jsx('div', { className: 'border-t border-border px-2 py-1.5 text-[0.6875rem] text-muted-foreground', children: t.probeNotice })
  ] })
}

function ProxyIndicator({ ctx }) {
  const t = getStrings()
  const [status, setStatus] = useState(null)
  const [helper, setHelper] = useState(null)
  const [release, setRelease] = useState(null)
  const [profiles, setProfiles] = useState([])
  const [activeProfile, setActiveProfile] = useState(null)
  const [helperBusy, setHelperBusy] = useState(false)
  const [proxyBusy, setProxyBusy] = useState(false)
  const [selectingProfile, setSelectingProfile] = useState(null)
  const [restartRequired, setRestartRequired] = useState(false)
  const [actionError, setActionError] = useState('')
  const [open, setOpen] = useState(false)

  useEffect(() => {
    let live = true
    let timer

    const check = async () => {
      try {
        const [result, helperResult, releaseResult, profileResult] = await Promise.all([
          ctx.rest('/status', { timeoutMs: 12000 }),
          ctx.rest('/helper/status', { timeoutMs: 12000 }),
          ctx.rest('/helper/release', { timeoutMs: 12000 }),
          ctx.rest('/proxies', { timeoutMs: 12000 })
        ])
        if (live) {
          setStatus(result)
          setHelper(helperResult)
          setRelease(releaseResult)
          setProfiles(profileResult.profiles ?? [])
          setActiveProfile(profileResult.active_profile ?? null)
          if (result && 'restart_required' in result) {
            setRestartRequired(Boolean(result.restart_required))
          }
        }
      } catch {
        if (live) {
          setStatus({ status: 'unreachable' })
          setHelper({ status: 'unavailable', reason: 'status API unavailable' })
          setRelease({ status: 'unavailable' })
          setProfiles([])
          setActiveProfile(null)
        }
      }
      if (live) timer = setTimeout(check, 30000)
    }

    void check()
    return () => {
      live = false
      if (timer) clearTimeout(timer)
    }
  }, [ctx])

  const selectProfile = async (profileId) => {
    setSelectingProfile(profileId)
    setActionError('')
    try {
      const result = await ctx.rest('/proxies/select', {
        method: 'POST',
        body: { profile_id: profileId },
        timeoutMs: 12000
      })
      setActiveProfile(result.active_profile ?? profileId)
      setRestartRequired(Boolean(result.restart_required))
      const nextStatus = await ctx.rest('/status', { timeoutMs: 12000 })
      setStatus(nextStatus)
    } catch {
      setActionError(t.actionFailed)
    } finally {
      setSelectingProfile(null)
    }
  }

  const disableProxy = async () => {
    if (proxyBusy) return
    setProxyBusy(true)
    setActionError('')
    try {
      if (helperActive) {
        const stopped = await ctx.rest('/helper/stop', { method: 'POST', timeoutMs: 60000 })
        setHelper(stopped)
      }
      const result = await ctx.rest('/proxies/disable', { method: 'POST', timeoutMs: 12000 })
      setStatus({ status: 'disabled' })
      setActiveProfile(null)
      setRestartRequired(Boolean(result.restart_required))
    } catch {
      setStatus({ status: 'error' })
      setActionError(t.actionFailed)
    } finally {
      setProxyBusy(false)
    }
  }

  if (!status) return null

  const providerState = status.status ?? 'unreachable'
  const helperState = helper?.status ?? 'unavailable'
  const label = t.status[providerState] ?? t.status.unreachable
  const helperActive = helperState === 'active' || helperState === 'starting'
  const toggleHelper = async () => {
    if (!helper || helperBusy || (helperState === 'unavailable' && release?.status !== 'available')) return
    setHelperBusy(true)
    setActionError('')
    const endpoint = helperState === 'unavailable' ? '/helper/download' : helperActive ? '/helper/stop' : '/helper/start'
    try {
      const result = await ctx.rest(endpoint, {
        method: 'POST',
        timeoutMs: 60000
      })
      if (endpoint === '/helper/download') {
        setHelper({ status: 'inactive', reason: 'helper downloaded; enable it to start' })
        setRelease({ ...release, status: 'installed' })
      } else setHelper(result)
    } catch {
      setHelper(endpoint === '/helper/download' ? { status: 'unavailable', reason: 'helper download failed' } : { status: 'error' })
      setActionError(t.actionFailed)
    } finally {
      setHelperBusy(false)
    }
  }

  return jsx(Popover, { open, onOpenChange: setOpen, children: [
    jsx(PopoverTrigger, { asChild: true, children: jsx(Button, {
      variant: 'ghost',
      size: 'micro',
      'aria-label': `${t.pluginName}: ${label}`,
      title: t.openStatus,
      className: ACTION_CLASS,
      children: jsxs('span', { className: 'inline-flex items-center gap-1.5', children: [jsx(Dot, { state: providerState }), jsx('span', { children: label })] })
    }) }),
    jsx(PopoverContent, { side: 'top', align: 'end', 'aria-label': t.pluginName, children: jsx(ProxyPanel, { t, status, helper, release, profiles, activeProfile, helperBusy, proxyBusy, selectingProfile, restartRequired, actionError, onSelectProfile: selectProfile, onManage: () => { setOpen(false); host.navigate('/hermes-egress-proxy-settings') }, onDisableProxy: disableProxy, onToggleHelper: toggleHelper }) })
  ] })
}

export default {
  id: 'hermes-egress-proxy',
  name: 'Hermes Egress Proxy',
  defaultEnabled: true,
  register(ctx) {
    ctx.register({
      id: 'manage',
      area: ROUTES_AREA,
      data: { path: '/hermes-egress-proxy-settings' },
      render: () => jsx(ProxyManagePage, { ctx })
    })
    ctx.register({
      id: 'status',
      area: 'statusBar.right',
      order: 130,
      render: () => jsx(ProxyIndicator, { ctx })
    })
  }
}
