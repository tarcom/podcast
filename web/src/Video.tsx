// Vodcasts: YouTube-udgaven af et podcastafsnit, spillet i YouTubes egen afspiller (IFrame API)
// inde i appen (2026-11-30). HTPC finder videoen (scraper/vodcast.py), serveren sender `video_id`
// med i køen (api/video.php). Positionen og "hørt" deles med lyden: videoen starter, hvor man
// slap med at lytte, gemmer sin plads undervejs, og "Lyt i stedet" fortsætter som lyd fra samme
// sekund.
//
// TO TIDSLINJER: lydfilen har ofte reklamer sat ind, som videoen ikke har (Store Penge 26/11: 1961
// sek. lyd mod ca. 1865 sek. video). Appen kender kun lydens tid — al tilstand gemmes i den — og
// komponenten regner om forholdsmæssigt efter de to længder (`tilVideo`/`tilLyd`). Så passer
// starten og slutningen altid, og midt i er fejlen højst en del af reklametiden. Uden omregningen
// startede en video "fra 32:20" i en 31 minutter lang video, og YouTube begyndte så forfra.
//
// Kun visning og YouTube: al tilstand (position, hørt, afspilleren) ligger i App.tsx.
import { useEffect, useRef, useState } from 'react'
import { IkonLuk } from './ikoner'
import { pushBack } from './lib/back'
import { fmtClock } from './lib/format'
import { logg } from './lib/logg'
import { holdSkaerm, kanFuldskaerm } from './lib/native'
import type { EpisodeRow } from './types'

// Det lille stykke af YouTubes IFrame API, der bruges her.
type YtPlayer = {
  playVideo: () => void
  seekTo: (sek: number, frem: boolean) => void
  pauseVideo: () => void
  getCurrentTime: () => number
  getDuration: () => number
  getPlayerState: () => number
  getAvailablePlaybackRates?: () => number[]
  setPlaybackRate?: (r: number) => void
  destroy: () => void
}
type YtNs = {
  Player: new (
    el: HTMLElement,
    opts: {
      videoId: string
      width?: string
      height?: string
      playerVars?: Record<string, string | number>
      events?: {
        onReady?: (e: { target: YtPlayer }) => void
        onStateChange?: (e: { data: number; target: YtPlayer }) => void
        onError?: (e: { data: number }) => void
      }
    },
  ) => YtPlayer
}
type YtWindow = Window & { YT?: YtNs; onYouTubeIframeAPIReady?: () => void }

const SLUT = 0
const SPILLER = 1
const PAUSE = 2

let ytLoader: Promise<YtNs> | null = null

/** Hent YouTubes IFrame API én gang. Fejler det (ingen dækning), kan det prøves igen næste gang. */
function hentYouTube(): Promise<YtNs> {
  const w = window as YtWindow
  if (w.YT?.Player) return Promise.resolve(w.YT)
  if (!ytLoader) {
    ytLoader = new Promise<YtNs>((resolve, reject) => {
      const forrige = w.onYouTubeIframeAPIReady
      w.onYouTubeIframeAPIReady = () => {
        forrige?.()
        if (w.YT) resolve(w.YT)
      }
      const s = document.createElement('script')
      s.src = 'https://www.youtube.com/iframe_api'
      s.async = true
      s.onerror = () => {
        ytLoader = null
        s.remove()
        reject(new Error('YouTube kunne ikke hentes'))
      }
      document.head.appendChild(s)
    })
  }
  return ytLoader
}

/** YouTubes fejlkoder → noget, man kan forstå. 101/150: ejeren tillader ikke afspilning udenfor YouTube. */
function fejltekst(kode: number): string {
  if (kode === 101 || kode === 150 || kode === 152) return 'YouTube-kanalen tillader ikke, at videoen vises uden for YouTube.'
  if (kode === 100) return 'Videoen findes ikke længere på YouTube.'
  if (kode === 5) return 'Videoen kan ikke afspilles her.'
  return `YouTube kunne ikke afspille videoen (fejl ${kode}).`
}

function youtubeUrl(videoId: string, sek = 0): string {
  return `https://www.youtube.com/watch?v=${videoId}${sek >= 5 ? `&t=${Math.floor(sek)}s` : ''}`
}

/** Nærmeste hastighed, YouTube kan (typisk 0,25-2 i kvarte trin): appens 1,2 bliver 1,25. */
function naermesteRate(rate: number, kan: number[]): number {
  if (!kan.length) return 1
  return kan.reduce((b, r) => (Math.abs(r - rate) < Math.abs(b - rate) ? r : b), kan[0])
}

type WakeLockSentinel = { release: () => Promise<void> }
type WakeLockNav = Navigator & { wakeLock?: { request: (t: 'screen') => Promise<WakeLockSentinel> } }

export function VideoSpiller({
  ep,
  start,
  lydDur,
  rate,
  meta,
  onFremdrift,
  onLuk,
  onSlut,
  onLyt,
  onForkert,
}: {
  ep: EpisodeRow
  start: number // sekunder i LYDENS tid: der, hvor man slap
  lydDur: number // lydens længde (sek.), som pladsen er gemt efter; 0 = ukendt
  rate: number // appens afspilningshastighed
  meta: string
  // Alle positioner ud er i LYDENS tid (pos) med lydens længde (dur).
  onFremdrift: (pos: number, dur: number) => void // ca. hvert 8. sekund, mens den spiller, og ved pause
  onLuk: (pos: number, dur: number) => void
  onSlut: () => void
  onLyt: (pos: number, dur: number) => void
  onForkert: () => Promise<void>
}) {
  const holder = useRef<HTMLDivElement>(null)
  const player = useRef<YtPlayer | null>(null)
  const sidst = useRef({ pos: start, dur: lydDur || ep.durationSec || 0 })
  const vd = useRef(ep.videoDurationSec || 0) // videoens længde; YouTubes egen, når afspilleren er klar
  const [klar, setKlar] = useState(false)
  const [fejl, setFejl] = useState('')
  const [forkert, setForkert] = useState<'' | 'spoerg' | 'sender'>('')

  // Callbacks i en ref, så afspilleren ikke bygges forfra, hver gang App tegner sig selv.
  const cb = useRef({ onFremdrift, onLuk, onSlut, onLyt })
  useEffect(() => {
    cb.current = { onFremdrift, onLuk, onSlut, onLyt }
  })

  // Lydens tid ↔ videoens tid, forholdsmæssigt (se øverst). Uden begge længder: uændret.
  const tilVideo = (p: number): number => {
    const v = vd.current
    if (!(lydDur > 0 && v > 0)) return p
    return Math.max(0, Math.min((p * v) / lydDur, v - 3))
  }
  const tilLyd = (p: number): number => {
    const v = vd.current
    if (!(lydDur > 0 && v > 0)) return p
    return Math.max(0, Math.min((p * lydDur) / v, lydDur))
  }

  // Startstedet rettes, så snart YouTube kender videoens længde: i onReady, eller først når den
  // spiller. Før længden kendes, kan lydens sekund ikke regnes om — og et sekund efter videoens
  // slutning ville få den til at "spille færdig" med det samme og markere afsnittet hørt.
  const startRettet = useRef(false)
  const retStart = (p: YtPlayer) => {
    if (startRettet.current) return
    try {
      const d = p.getDuration()
      if (!(d > 0)) return
      vd.current = d
      startRettet.current = true
      const maal = tilVideo(start)
      if (start > 0 && Math.abs(p.getCurrentTime() - maal) > 4) p.seekTo(maal, true)
    } catch {
      /* så starter den, hvor YouTube vil */
    }
  }

  /** Hvor videoen er nået til, i videoens egen tid (til "Åbn i YouTube"). */
  const videoTid = (): number => {
    try {
      const t = player.current?.getCurrentTime() || 0
      if (t > 0) return t
    } catch {
      /* afspilleren er ved at blive revet ned */
    }
    return tilVideo(sidst.current.pos)
  }

  /** Hvor videoen er nået til, i LYDENS tid — det, App gemmer. */
  const position = (): { pos: number; dur: number } => {
    const p = player.current
    if (p) {
      try {
        const d = p.getDuration()
        if (d > 0) vd.current = d
        const t = p.getCurrentTime()
        if (t > 0) sidst.current = { pos: tilLyd(t), dur: lydDur || d || sidst.current.dur }
      } catch {
        /* afspilleren er ved at blive revet ned */
      }
    }
    return sidst.current
  }

  // Skærmen skal blive tændt, mens videoen spiller: app'en fra 3.4 (FLAG_KEEP_SCREEN_ON), ellers
  // Screen Wake Lock i browseren. Slippes ved pause og når videoen lukkes.
  const laas = useRef<WakeLockSentinel | null>(null)
  const skaerm = (taendt: boolean) => {
    if (holdSkaerm(taendt)) return
    const nav = navigator as WakeLockNav
    if (taendt && !laas.current && nav.wakeLock) {
      nav.wakeLock.request('screen').then((l) => { laas.current = l }).catch(() => {})
    } else if (!taendt && laas.current) {
      laas.current.release().catch(() => {})
      laas.current = null
    }
  }

  useEffect(() => {
    let doed = false
    let timer = 0
    logg('video:start', { ep: ep.episodeId, feed: ep.feedId, video: ep.videoId, fra: Math.round(start) })
    hentYouTube()
      .then((YT) => {
        if (doed || !holder.current || !ep.videoId) return
        const el = document.createElement('div')
        holder.current.appendChild(el)
        player.current = new YT.Player(el, {
          videoId: ep.videoId,
          width: '100%',
          height: '100%',
          playerVars: {
            autoplay: 1,
            // Kun når videoens længde er kendt: et start efter videoens slutning får YouTube til at
            // begynde forfra. Ellers spoles der i onReady, når længden er kendt.
            start: vd.current ? Math.floor(tilVideo(start)) : 0,
            playsinline: 1, // i appen, ikke YouTubes egen fuldskærm med det samme
            rel: 0, // kun forslag fra samme kanal bagefter
            fs: kanFuldskaerm ? 1 : 0, // app'en før 3.4 kan ikke vise fuld skærm — vend telefonen i stedet
            origin: window.location.origin,
          },
          events: {
            onReady: (e) => {
              if (doed) return
              setKlar(true)
              retStart(e.target)
              try {
                const kan = e.target.getAvailablePlaybackRates?.() || []
                const r = naermesteRate(rate, kan)
                if (r !== 1) e.target.setPlaybackRate?.(r)
              } catch {
                /* hastigheden er ikke vigtig nok til at vælte noget */
              }
              e.target.playVideo()
            },
            onStateChange: (e) => {
              if (doed) return
              if (e.data === SPILLER) {
                retStart(e.target)
                skaerm(true)
              } else if (e.data === PAUSE) {
                skaerm(false)
                const { pos, dur } = position()
                cb.current.onFremdrift(pos, dur)
              } else if (e.data === SLUT) {
                skaerm(false)
                logg('video:slut', { ep: ep.episodeId, video: ep.videoId })
                cb.current.onSlut()
              }
            },
            onError: (e) => {
              if (doed) return
              logg('video:fejl', { ep: ep.episodeId, video: ep.videoId, kode: e.data })
              setFejl(fejltekst(e.data))
            },
          },
        })
        timer = window.setInterval(() => {
          const p = player.current
          if (!p) return
          try {
            if (p.getPlayerState() !== SPILLER) return
          } catch {
            return
          }
          const { pos, dur } = position()
          cb.current.onFremdrift(pos, dur)
        }, 8000)
      })
      .catch(() => {
        if (!doed) setFejl('YouTube kunne ikke hentes — er der forbindelse?')
      })
    return () => {
      doed = true
      window.clearInterval(timer)
      skaerm(false)
      try {
        player.current?.destroy()
      } catch {
        /* allerede væk */
      }
      player.current = null
    }
    // Bygges kun forfra, hvis det er et andet afsnit; start og rate gælder fra begyndelsen.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ep.episodeId, ep.videoId])

  const luk = () => {
    const { pos, dur } = position()
    logg('video:luk', { ep: ep.episodeId, pos: Math.round(pos) })
    cb.current.onLuk(pos, dur)
  }
  const lyt = () => {
    const { pos, dur } = position()
    logg('video:lyt', { ep: ep.episodeId, pos: Math.round(pos) })
    try {
      player.current?.pauseVideo()
    } catch {
      /* ligegyldigt */
    }
    cb.current.onLyt(pos, dur)
  }

  // Androids tilbage-knap lukker videoen (og gemmer pladsen).
  const lukRef = useRef(luk)
  useEffect(() => {
    lukRef.current = luk
  })
  useEffect(() => pushBack(() => { lukRef.current(); return true }), [])

  // "Åbn i YouTube" fra der, hvor videoen er nået til: adressen sættes først, når der trykkes.
  const tilYouTube = (e: { currentTarget: HTMLAnchorElement }) => {
    if (ep.videoId) e.currentTarget.href = youtubeUrl(ep.videoId, videoTid())
  }
  // Startadressen (før der er trykket): YouTube-tid, så godt det kan regnes ud nu.
  const startTilYt = lydDur > 0 && (ep.videoDurationSec || 0) > 0 ? Math.min((start * ep.videoDurationSec!) / lydDur, ep.videoDurationSec! - 3) : start
  // Er lyden mærkbart længere end videoen, siges det, så et skævt sted ikke ligner en fejl.
  const reklameMin = lydDur > 0 && ep.videoDurationSec ? Math.round((lydDur - ep.videoDurationSec) / 60) : 0

  const kanLyttes = !!ep.audioUrl
  return (
    <div className="video-bag" role="dialog" aria-label="Video">
      <div className="video-top">
        <button className="video-ikon" onClick={luk} aria-label="Luk videoen" title="Luk videoen — pladsen huskes">
          <IkonLuk size={22} />
        </button>
        <span className="video-kilde">▶ YouTube</span>
      </div>
      <div className="video-ramme">
        <div ref={holder} className="video-holder" />
        {!klar && !fejl && <div className="video-venter"><span className="spinner" aria-hidden="true" /></div>}
        {fejl && (
          <div className="video-fejl">
            <p>{fejl}</p>
            {ep.videoId && (
              <a className="linkout-btn" href={youtubeUrl(ep.videoId, startTilYt)} target="_blank" rel="noopener noreferrer" onClick={tilYouTube}>
                ↗ Åbn i YouTube
              </a>
            )}
          </div>
        )}
        {/* Telefonen på tværs: kun videoen. Uden den her knap var tilbage-knappen eneste vej ud. */}
        <button className="video-ikon video-luk-flyd" onClick={luk} aria-label="Luk videoen">
          <IkonLuk size={20} />
        </button>
      </div>
      <div className="video-info">
        <strong>{ep.title}</strong>
        <span>{meta}{start >= 30 ? ` · fortsætter fra ${fmtClock(start)} i lyden` : ''}</span>
        {start >= 30 && reklameMin >= 1 && (
          <span className="video-note">
            Lyden er ca. {reklameMin} min. længere end videoen (reklamer), så stedet er regnet om og kan være lidt ved siden af.
          </span>
        )}
      </div>
      <div className="video-knapper">
        {kanLyttes && (
          <button className="primary" onClick={lyt} title="Stop videoen og lyt videre fra samme sted">
            🎧 Lyt i stedet
          </button>
        )}
        {ep.videoId && (
          <a className="ghost" href={youtubeUrl(ep.videoId, startTilYt)} target="_blank" rel="noopener noreferrer" onClick={tilYouTube}>
            ↗ Åbn i YouTube
          </a>
        )}
      </div>
      <div className="video-forkert">
        {forkert === '' && (
          <button className="link-knap" onClick={() => setForkert('spoerg')}>Er det den forkerte video?</button>
        )}
        {forkert !== '' && (
          <span>
            Fjern videoen fra afsnittet?{' '}
            <button className="link-knap fare" disabled={forkert === 'sender'}
                    onClick={() => { setForkert('sender'); onForkert().catch(() => setForkert('spoerg')) }}>
              {forkert === 'sender' ? 'Fjerner …' : 'Ja, fjern den'}
            </button>{' '}
            <button className="link-knap" onClick={() => setForkert('')}>Nej</button>
          </span>
        )}
      </div>
    </div>
  )
}
