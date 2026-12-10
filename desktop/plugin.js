import { Button, Popover, PopoverContent, PopoverTrigger, pluginSettingsHref } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'
import { jsx, jsxs } from 'react/jsx-runtime'

const COPY = {
  reachable: 'Provider proxy reachable',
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
  degraded: 'bg-yellow-500', unreachable: 'bg-yellow-500', invalid: 'bg-destructive',
  error: 'bg-destructive', disabled: 'bg-muted-foreground', inactive: 'bg-muted-foreground',
  unavailable: 'bg-muted-foreground'
}

function Dot({ state }) {
  return jsx('span', {
    'aria-hidden': 'true',
    className: `inline-block size-1.5 shrink-0 rounded-full ${STATE_CLASS[state] ?? STATE_CLASS.unavailable}`
  })
}

function ProxyProfiles({ profiles, activeProfile }) {
  if (!profiles?.length) return jsx('div', { className: 'text-[0.6875rem] text-muted-foreground', children: 'No proxy profile configured' })
  return jsxs('div', { className: 'space-y-1', children: [
    jsx('div', { className: 'text-[0.6875rem] text-muted-foreground', children: 'Active proxy' }),
    ...profiles.map(profile => jsx('div', {
      key: profile.id,
      'aria-current': profile.id === activeProfile ? 'true' : undefined,
      className: `rounded px-1.5 py-1 text-xs ${profile.id === activeProfile ? 'bg-muted font-medium' : 'text-muted-foreground'}`,
      children: profile.name
    }))
  ] })
}

function ProxyPanel({ status, helper, release, profiles, activeProfile, helperBusy, onManage, onToggleHelper }) {
  const state = status?.status ?? 'unreachable'
  const country = status?.country_code ? ` · ${status.country_code}` : ''
  const latency = status?.latency_ms == null ? '' : ` · ${status.latency_ms} ms`
  const helperState = helper?.status ?? 'unavailable'
  const helperActive = helperState === 'active' || helperState === 'starting'
  const action = helperActive ? 'Stop helper' : helperState === 'unavailable' ? 'Download helper' : 'Enable helper'
  return jsxs('div', { className: 'min-w-64 space-y-0', children: [
    jsxs('div', { className: 'space-y-1.5 p-2', children: [
      jsxs('div', { className: 'flex items-center gap-2 font-medium', children: [jsx(Dot, { state }), jsx('span', { children: 'Provider transport' })] }),
      jsx('div', { className: 'text-xs text-muted-foreground', children: `${COPY[state] ?? COPY.unreachable}${country}${latency}` }),
      jsx('div', { className: 'text-[0.6875rem] text-muted-foreground', children: 'Supported model paths only · proxy-only mode' }),
      jsx(ProxyProfiles, { profiles, activeProfile }),
      jsx(Button, { variant: 'ghost', size: 'micro', onClick: onManage, children: 'Manage proxies' })
    ] }),
    jsxs('div', { className: 'space-y-1.5 border-t border-border p-2', children: [
      jsxs('div', { className: 'flex items-center gap-2 font-medium', children: [jsx(Dot, { state: helperState }), jsx('span', { children: 'Windows helper' })] }),
      jsx('div', { className: 'text-xs text-muted-foreground', children: HELPER_COPY[helperState] ?? HELPER_COPY.unavailable }),
      jsx('div', { className: 'text-[0.6875rem] text-muted-foreground', children: 'Hermes process tree · IPv4/TCP · Administrator required' }),
      release?.status === 'available' ? jsx('div', { className: 'text-[0.6875rem] text-muted-foreground', children: `Release ${release.version} · ${release.filename}` }) : null,
      release?.status === 'unavailable' ? jsx('div', { className: 'text-[0.6875rem] text-muted-foreground', children: 'Helper download is not configured for this build' }) : null,
      jsx(Button, { variant: 'ghost', size: 'micro', disabled: helperBusy || (helperState === 'unavailable' && release?.status !== 'available'), onClick: onToggleHelper, children: helperBusy ? 'Working…' : action })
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
      children: jsxs('span', { className: 'inline-flex items-center gap-1.5', children: [jsx(Dot, { state: providerState }), jsx('span', { children: label })] })
    }) }),
    jsx(PopoverContent, { side: 'top', align: 'end', 'aria-label': 'Hermes Egress Proxy', children: jsx(ProxyPanel, { status, helper, release, profiles, activeProfile, helperBusy, onManage: () => ctx.host.navigate(pluginSettingsHref('hermes-egress-proxy')), onToggleHelper: toggleHelper }) })
  ] })
}

export default {
  id: 'hermes-egress-proxy',
  name: 'Hermes Egress Proxy',
  defaultEnabled: false,
  register(ctx) {
    ctx.register({
      id: 'status',
      area: 'statusBar.right',
      order: 130,
      render: () => jsx(ProxyIndicator, { ctx })
    })
  }
}
