// Tv'et i stuen (LG + Kodi + Denon), Google Home-højttalerne og fanen Lyd — tjenesten tv-helper på
// HTPC, projektet `tv`. Her bruges den til "Afspil på …", video fra HTPC og Lyd. Fjernbetjeningen
// til tv'et var fanen Stuen indtil 2026-11-30; nu er den aogj.com/tv (og Kodi på tv'et).
//
// TO VEJE TIL HTPC:
// - I Chrome henter siden direkte fra http://192.168.1.85:8097. Det kræver, at Chrome har givet
//   aogj.com lov til "enheder på dit lokale netværk" (samme tilladelse som aogj.com/tv), og det
//   virker kun hjemme.
// - I Android-app'en må WebView'en ikke kalde http fra en https-side, og den kan ikke spørge om
//   lov. Der går kaldet gennem app'en: AndroidHost.tvKald → Kotlin laver kaldet → svaret kommer
//   tilbage i window.__dkPodTvSvar.
import { host } from './native'

export const TV_BASE = 'http://192.168.1.85:8097'

export type TvMeta = { episodeId?: number; feedId?: number; durationSec?: number }

export type TvSpiller = {
  titel: string
  sti: string | null
  fil?: string | null
  type?: string | null
  tid: number
  laengde: number
  pause: boolean
  undertekst: string | null
  antal_undertekster: number
  lydspor: string | null
  antal_lydspor: number
  podcast?: TvMeta | null
}

/** Podcasten fra appen, der spiller et andet sted end telefonen (Kodi på tv'et eller en højttaler). */
export type TvFjern = {
  maal: string // "stuen" eller højttalerens Cast-id
  navn: string
  titel: string | null
  podcast: TvMeta | null
  spiller: boolean
  pause: boolean
  tid: number
  laengde: number
  slut: boolean
  lydstyrke?: number | null // højttaler 0-100, Denon'en 0-98
}

export type TvStatus = {
  tv: { taendt: boolean; app: string | null; skaerm?: boolean }
  kodi: { koerer: boolean; spiller: TvSpiller | null } | null
  denon: { taendt: boolean; indgang: string | null; lydstyrke: number | null; mute: boolean } | null
  job: { trin: string | null; fejl: string | null; sti: string | null; tid: number; url?: string | null; titel?: string | null; maal?: string | null }
  fjern?: TvFjern | null // fra tv-helper 2026-11-17
}

/** Et sted, en podcast kan spilles: tv'et i stuen eller en Google Home-højttaler. */
export type TvMaal = { id: string; navn: string; type: 'tv' | 'cast'; model?: string; gruppe?: boolean }

/** En video på HTPC's disk (torrent eller DR TV-afsnit), klar til tv'et eller telefonen. */
export type TvVideo = { sti: string; titel: string; url?: string; type?: string; str?: number }
export type TvFund = TvVideo & {
  fundet: boolean
  mappe?: boolean
  antal?: number
  afspil?: string | null // den ene video i mappen, ellers null (sæsonpakke: se filer)
  filer?: TvVideo[]
}

/** HTPC kunne ikke nås — typisk fordi man ikke er hjemme. */
export class TvUnreachable extends Error {}

type Ventende = { resolve: (v: unknown) => void; reject: (e: Error) => void; timer: number }
const ventende = new Map<string, Ventende>()
let naesteId = 0

if (typeof window !== 'undefined') {
  ;(window as unknown as { __dkPodTvSvar?: (id: string, status: number, tekst: string) => void }).__dkPodTvSvar = (
    id,
    status,
    tekst,
  ) => {
    const v = ventende.get(id)
    if (!v) return
    ventende.delete(id)
    window.clearTimeout(v.timer)
    if (status === 0) v.reject(new TvUnreachable(tekst || 'ingen forbindelse'))
    else if (status >= 400) v.reject(new Error(tekst || `HTTP ${status}`))
    else {
      try {
        v.resolve(JSON.parse(tekst))
      } catch {
        v.reject(new Error('ugyldigt svar fra HTPC'))
      }
    }
  }
}

function viaApp<T>(metode: string, sti: string, krop: unknown, timeoutMs: number): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const id = `tv${++naesteId}`
    const timer = window.setTimeout(() => {
      ventende.delete(id)
      reject(new TvUnreachable('timeout'))
    }, timeoutMs)
    ventende.set(id, { resolve: resolve as (v: unknown) => void, reject, timer })
    host!.tvKald!(id, metode, sti, krop === undefined ? '' : JSON.stringify(krop))
  })
}

async function viaFetch<T>(metode: string, sti: string, krop: unknown, timeoutMs: number): Promise<T> {
  const ctl = new AbortController()
  const timer = window.setTimeout(() => ctl.abort(), timeoutMs)
  let r: Response
  try {
    r = await fetch(TV_BASE + sti, {
      method: metode,
      cache: 'no-store',
      headers: krop === undefined ? undefined : { 'Content-Type': 'application/json' },
      body: krop === undefined ? undefined : JSON.stringify(krop),
      signal: ctl.signal,
    })
  } catch {
    throw new TvUnreachable('ingen forbindelse')
  } finally {
    window.clearTimeout(timer)
  }
  if (!r.ok) throw new Error((await r.text().catch(() => '')) || `HTTP ${r.status}`)
  return (await r.json()) as T
}

function kald<T>(metode: 'GET' | 'POST', sti: string, krop?: unknown, timeoutMs = 9000): Promise<T> {
  return host?.tvKald ? viaApp<T>(metode, sti, krop, timeoutMs) : viaFetch<T>(metode, sti, krop, timeoutMs)
}

export const tvStatus = () => kald<TvStatus>('GET', '/api/status')
export const tvAfspil = (sti: string) => kald<{ ok: boolean }>('POST', '/api/afspil', { sti })
/** En podcast på tv'et (maal "stuen") eller en højttaler: afspilles fra `start` sekunder. */
export const tvAfspilUrl = (
  url: string,
  titel: string,
  start: number,
  meta: TvMeta,
  maal = 'stuen',
  ekstra: { billede?: string; udgiver?: string } = {},
) => kald<{ ok: boolean }>('POST', '/api/afspil', { url, titel, start: Math.floor(start), meta, maal, ...ekstra })
/** Hvor en podcast kan spilles ud over telefonen. */
export const tvMaal = () => kald<{ maal: TvMaal[] }>('GET', '/api/maal', undefined, 6000)
/** Pause, spol og stop på det, appen har sendt et andet sted hen. */
export const tvFjern = (handling: string, ekstra: Record<string, unknown> = {}) =>
  kald<{ ok: boolean }>('POST', '/api/fjern', { handling, ...ekstra })
/** En torrent (navnet fra qBittorrent) eller et DR TV-afsnit (DR's nummer) på disken. */
export const tvFind = (q: { navn?: string; drtv?: string }) =>
  kald<TvFund>(
    'GET',
    '/api/find?' + (q.drtv ? `drtv=${encodeURIComponent(q.drtv)}` : `navn=${encodeURIComponent(q.navn || '')}`),
    undefined,
    20000,
  )

/** Et job (tænd, afspil) er i gang på HTPC, hvis trinnet er nyt og ikke et sluttrin. */
export function jobIGang(s: TvStatus | null): boolean {
  const j = s?.job
  return !!j?.trin && !['Afspiller', 'Klar', 'Fejl'].includes(j.trin) && Date.now() / 1000 - j.tid < 120
}

// ---------- fanen Lyd: Sonos og radioen i stuen ----------
// tv-helper sender Sonos videre til sonos_helper på HTPC (samme som CYD-boardene, aogj.com/sonos
// og sonos-tray på BOOK6) og styrer selv radioen på Denon'en med HEOS — det, der før kun var
// sonos-tray's radioikon. Samme vej som resten, så det også virker i Android-app'en.
export type SonosGruppe = {
  coord: string
  members: string[]
  state: string // PLAYING, PAUSED_PLAYBACK, STOPPED, TRANSITIONING
  title?: string
  title_utf8?: string
  volume: string | number
}
export type SonosStatus = {
  online: Record<string, boolean>
  favorites: string[]
  groups: SonosGruppe[]
  active: { rooms: string; coord: string; state: string; title: string; volume: string | number }
  fejl?: string
}
export type RadioStatus = {
  spiller?: boolean
  heos?: string
  station?: string | null
  kanal: string
  kanaler: string[]
  indgang?: string
  lydstyrke?: number | null
  tv?: boolean
  travl?: boolean
  fejl?: string | null
}
/** Spaen: den gamle Sonos-forstærker (S1) ved udespaen, styret direkte af tv-helper. */
export type SpaStatus = {
  spiller?: boolean
  tilstand?: string
  kilde?: string | null // favoritten (radio), eller den app'en startede (playliste)
  nummer?: string | null // "nummer – kunstner"
  lydstyrke?: number | null
  sluk_om?: number | null // sekunder, til sleep-timeren slukker
  minutter: number // timerens længde
  valg: number[]
  favorit?: string // ▶ spiller den
  favoritter?: string[]
  travl?: boolean
  fejl?: string
}
export type LydStatus = { sonos: SonosStatus; radio: RadioStatus; spa?: SpaStatus }

export const lydStatus = () => kald<LydStatus>('GET', '/api/lyd', undefined, 15000)

// ---------- Hele huset (2026-12-02) ----------
// Radio og YouTube-playlister i takt i køkkenet (Sonos) og stuen (Denon) gennem Music Assistant —
// det samme som panelet i sonos-tray på BOOK6. Lydstyrker er på Sonos' skala 0-100; tv-helper
// oversætter til Denon'ens. Se tv/README.md (/api/hus).
export type HusZone = {
  id: string // kokken, stuen, stue_sonos, sove, kontor
  navn: string
  kan_med: boolean
  foelger: boolean // hænges på køkkenet (Play:1'erne): kan kun være med, når køkkenet er
  med: boolean
  online: boolean
  lydstyrke: number | null
  mute: boolean
  spiller: boolean
  hus: boolean // spiller med i huset lige nu
  andet: string | null // det, rummet ellers spiller
  denon?: number | null
  tv?: boolean
  balance?: number // kun stuen: -100 venstre … 100 højre (kun AirPlay, aldrig tv'et)
}
export type HusStatus = {
  spiller: boolean
  noget: boolean
  kilde: 'radio' | 'playliste' | 'podcast'
  kanal: string
  titel: string | null
  kanaler: string[]
  playlister: { uri: string; navn: string }[]
  /** Besked, når Music Assistants login til YouTube Music er udløbet (ellers null) */
  ytm?: string | null
  zoner: HusZone[]
  travl: string | null
  fejl: string | null
  nede?: boolean
}
export const husStatus = () => kald<HusStatus>('GET', '/api/hus', undefined, 15000)
/** spil {kanal|playliste}, stop_alt, med {zone, til}, lyd {delta|saet}, mute {zone, til},
 *  naeste, forrige, balance {vaerdi}. Spil/stop/med svarer med det samme (travl i status). */
export const husKommando = (data: Record<string, unknown>) =>
  kald<{ ok: boolean; lydstyrker?: Record<string, number>; balance?: number }>('POST', '/api/hus', data, 20000)
export const spaStatus = () => kald<SpaStatus>('GET', '/api/spa', undefined, 15000)
export const sonosKommando = (kommando: string, felter: Record<string, string | number> = {}) =>
  kald<{ ok?: boolean }>('POST', '/api/sonos', { kommando, ...felter }, 20000)
export const sonosCover = (rooms: string) =>
  kald<{ data: string | null }>('GET', `/api/sonos/cover?rooms=${encodeURIComponent(rooms)}`, undefined, 15000)
/** Start og stop svarer med det samme; om radioen spiller, ses i lydStatus(). */
export const radioKommando = (handling: string, kanal?: string) =>
  kald<{ ok: boolean; lydstyrke?: number }>('POST', '/api/radio', kanal ? { handling, kanal } : { handling })
/** Spaen: "spil" (favorit, minutter), "stop", "lyd_op", "lyd_ned", "timer" (minutter). */
export const spaKommando = (handling: string, ekstra: Record<string, string | number> = {}) =>
  kald<{ ok: boolean; lydstyrke?: number }>('POST', '/api/spa', { handling, ...ekstra }, 20000)
