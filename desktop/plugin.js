import { Button, Popover, PopoverContent, PopoverTrigger, host, ROUTES_AREA } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'
import { jsx, jsxs } from 'react/jsx-runtime'

const COPY = {
  reachable: 'Provider proxy reachable',
  disabled: 'Provider proxy disabled',
  invalid: 'Provider proxy invalid',
  unreachable: 'Provider proxy unavailable'
}

const HELPER_COPY = {
  starting: 'Redirect helper starting',
  active: 'Redirect helper active · IPv4/TCP',
  degraded: 'Redirect helper degraded',
  error: 'Redirect helper error',
  inactive: 'Redirect helper inactive',
  unavailable: 'Redirect helper unavailable'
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

function Dot({ state }) {
  return jsx('span', {
    'aria-hidden': 'true',
    className: `inline-block size-1.5 shrink-0 rounded-full ${STATE_CLASS[state] ?? STATE_CLASS.unavailable}`
  })
}

function ProxyProfiles({ profiles, activeProfile, onSelectProfile, selectingProfile }) {
  if (!profiles?.length) return jsx('div', { className: 'text-[0.6875rem] text-muted-foreground', children: 'No proxy profile configured' })
  return jsxs('div', { className: 'space-y-1', children: [
    jsx('div', { className: 'text-[0.6875rem] text-muted-foreground', children: 'Active proxy' }),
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
          children: selectingProfile === profile.id ? 'Saving…' : profile.id === activeProfile ? 'Active' : 'Use'
        })
      ]
    }))
  ] })
}

function ProxyManagePage({ ctx }) {
  const [profiles, setProfiles] = useState([])
  useEffect(() => {
    void ctx.rest('/proxies', { timeoutMs: 12000 }).then(result => setProfiles(result.profiles ?? [])).catch(() => setProfiles([]))
  }, [ctx])
  return jsxs('div', { className: 'mx-auto max-w-2xl space-y-4 p-6', children: [
    jsx('h1', { className: 'text-xl font-semibold', children: 'Hermes Egress Proxy' }),
    jsx('p', { className: 'text-sm text-muted-foreground', children: 'Manage named proxy profiles. Credentials are protected and are not shown here.' }),
    jsxs('div', { className: 'space-y-2 rounded border border-border p-4', children: [
      jsx('div', { className: 'font-medium', children: 'Proxy profiles' }),
      profiles.length ? profiles.map(profile => jsx('div', { className: 'rounded border border-border px-3 py-2 text-sm', children: profile.name }, profile.id)) : jsx('div', { className: 'text-sm text-muted-foreground', children: 'No proxy profiles configured' })
    ] }),
    jsx('div', { className: 'text-xs text-muted-foreground', children: 'Use Settings → Plugins to edit profiles and protected credentials.' })
  ] })
}

function ProxyPanel({ status, helper, release, profiles, activeProfile, helperBusy, proxyBusy, selectingProfile, restartRequired, onSelectProfile, onManage, onDisableProxy, onToggleHelper }) {
  const state = status?.status ?? 'unreachable'
  const country = status?.country_code ? ` · ${status.country_code}` : ''
  const latency = status?.latency_ms == null ? '' : ` · ${status.latency_ms} ms`
  const helperState = helper?.status ?? 'unavailable'
  const helperActive = helperState === 'active' || helperState === 'starting'
  const action = helperActive ? 'Stop helper' : helperState === 'unavailable' ? 'Download helper' : 'Enable helper'
  const providerTone = STATE_TONE[state] ?? STATE_TONE.unreachable
  const helperTone = STATE_TONE[helperState] ?? STATE_TONE.unavailable
  return jsxs('div', { className: 'min-w-64 space-y-0', children: [
    jsxs('div', { className: `space-y-1.5 border-l-2 p-2 ${providerTone.border} ${providerTone.surface}`, style: { borderLeftColor: providerTone.borderColor, backgroundColor: providerTone.surfaceColor }, children: [
      jsxs('div', { className: `flex items-center gap-2 font-medium ${providerTone.text}`, style: { color: providerTone.textColor }, children: [jsx(Dot, { state }), jsx('span', { children: 'Provider transport' })] }),
      jsx('div', { className: 'text-xs text-muted-foreground', children: `${COPY[state] ?? COPY.unreachable}${country}${latency}` }),
      jsx('div', { className: 'text-[0.6875rem] text-muted-foreground', children: 'Supported model paths only · proxy-only mode' }),
      jsx(ProxyProfiles, { profiles, activeProfile, onSelectProfile, selectingProfile }),
      restartRequired ? jsx('div', { className: 'text-[0.6875rem] text-muted-foreground', children: 'Gateway restart required to apply the selected proxy.' }) : null,
      jsxs('div', { className: 'flex flex-wrap gap-1.5', children: [
        jsx(Button, { variant: 'ghost', size: 'micro', className: ACTION_CLASS, 'aria-label': 'Manage proxies', onClick: onManage, children: 'Manage proxies' }),
        state !== 'disabled' ? jsx(Button, { variant: 'ghost', size: 'micro', className: 'border border-red-400/70 text-red-400 hover:border-red-300 hover:bg-red-500/10', disabled: proxyBusy, onClick: onDisableProxy, children: proxyBusy ? 'Disabling…' : 'Disable proxy' }) : null
      ] })
      ] }),
      jsxs('div', { className: `space-y-1.5 border-t border-border border-l-2 p-2 ${helperTone.border} ${helperTone.surface}`, style: { borderLeftColor: helperTone.borderColor, backgroundColor: helperTone.surfaceColor }, children: [
      jsxs('div', { className: `flex items-center gap-2 font-medium ${helperTone.text}`, style: { color: helperTone.textColor }, children: [jsx(Dot, { state: helperState }), jsx('span', { children: 'Windows helper' })] }),
      jsx('div', { className: 'text-xs text-muted-foreground', children: HELPER_COPY[helperState] ?? HELPER_COPY.unavailable }),
      jsx('div', { className: 'text-[0.6875rem] text-muted-foreground', children: 'Hermes process tree · IPv4/TCP · Administrator required' }),
      release?.status === 'available' ? jsx('div', { className: 'text-[0.6875rem] text-muted-foreground', children: `Release ${release.version} · ${release.filename}` }) : null,
      release?.status === 'unavailable' ? jsx('div', { className: 'text-[0.6875rem] text-muted-foreground', children: 'Helper download is not configured for this build' }) : null,
      jsx(Button, { variant: 'ghost', size: 'micro', className: ACTION_CLASS, disabled: helperBusy || (helperState === 'unavailable' && release?.status !== 'available'), onClick: onToggleHelper, children: helperBusy ? 'Working…' : action })
    ] }),
    jsx('div', { className: 'border-t border-border px-2 py-1.5 text-[0.6875rem] text-muted-foreground', children: 'Probe status is not proof that every route is protected.' })
  ] })
}

function ProxyIndicator({ ctx }) {
  const [status, setStatus] = useState(null)
  const [helper, setHelper] = useState(null)
  const [release, setRelease] = useState(null)
  const [profiles, setProfiles] = useState([])
  const [activeProfile, setActiveProfile] = useState(null)
  const [helperBusy, setHelperBusy] = useState(false)
  const [proxyBusy, setProxyBusy] = useState(false)
  const [selectingProfile, setSelectingProfile] = useState(null)
  const [restartRequired, setRestartRequired] = useState(false)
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
    try {
      const result = await ctx.rest('/proxies/select', {
        method: 'POST',
        body: { profile_id: profileId }
      })
      setActiveProfile(result.active_profile ?? profileId)
      setRestartRequired(Boolean(result.restart_required))
    } finally {
      setSelectingProfile(null)
    }
  }

  const disableProxy = async () => {
    if (proxyBusy) return
    setProxyBusy(true)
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
    } finally {
      setProxyBusy(false)
    }
  }

  if (!status) return null

  const providerState = status.status ?? 'unreachable'
  const helperState = helper?.status ?? 'unavailable'
  const label = COPY[providerState] ?? COPY.unreachable
  const helperActive = helperState === 'active' || helperState === 'starting'
  const toggleHelper = async () => {
    if (!helper || helperBusy || (helperState === 'unavailable' && release?.status !== 'available')) return
    setHelperBusy(true)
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
    } finally {
      setHelperBusy(false)
    }
  }

  return jsx(Popover, { open, onOpenChange: setOpen, children: [
    jsx(PopoverTrigger, { asChild: true, children: jsx(Button, {
      variant: 'ghost',
      size: 'micro',
      'aria-label': `Hermes Egress Proxy: ${label}`,
      title: 'Open Hermes Egress Proxy status',
      className: ACTION_CLASS,
      children: jsxs('span', { className: 'inline-flex items-center gap-1.5', children: [jsx(Dot, { state: providerState }), jsx('span', { children: label })] })
    }) }),
    jsx(PopoverContent, { side: 'top', align: 'end', 'aria-label': 'Hermes Egress Proxy', children: jsx(ProxyPanel, { status, helper, release, profiles, activeProfile, helperBusy, proxyBusy, selectingProfile, restartRequired, onSelectProfile: selectProfile, onManage: () => { setOpen(false); host.navigate('/hermes-egress-proxy-settings') }, onDisableProxy: disableProxy, onToggleHelper: toggleHelper }) })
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
