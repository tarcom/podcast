// Fanen Lyd (2026-12-02): det samme som panelet i sonos-tray på BOOK6.
//
// Hele huset: radio og YouTube-playlister i takt i køkkenet (Sonos) og stuen (Denon) gennem Music
// Assistant, styret af tv-helper (/api/hus): ▶/⏸, − og + (alle rum på samme lydstyrke), kanalerne,
// playlisterne og rummene (med, lydløs, lydstyrke) og balancen i stuen. Spaen (den gamle S1-forstærker
// ved udespaen) er det andet kort: favoritter, lydstyrke og en sluk-timer, som er forstærkerens egen.
// Kortene for Sonos-grupperne og HEOS-radioen fra 2026-11-17 er væk: Hele huset gør det samme.
//
// Siden spørger hvert 3. sekund, mens fanen er åben (hvert sekund, mens den venter på, at et tryk
// slår igennem — Denon'en er op til 10-20 s om at tænde). Virker kun hjemme.
import { useCallback, useEffect, useRef, useState } from 'react'
import { IkonForrige, IkonHoejttaler, IkonLydloes, IkonNaeste, IkonPause, IkonPlay, IkonSpa, IkonStop } from './ikoner'
import {
  husKommando,
  husStatus,
  spaKommando,
  spaStatus,
  TvUnreachable,
  type HusStatus,
  type HusZone,
  type SpaStatus,
} from './lib/tv'

const KORT: Record<string, string> = { 'DR P4 Nordjylland': 'P4 Nord', 'DR P8 Jazz': 'P8 Jazz' }
const kortNavn = (k: string) => KORT[k] || k.replace('DR ', '')

function varighed(min: number): string {
  return min < 60 ? `${min} min` : `${min / 60} t`
}
function klokken(ms: number): string {
  return new Date(ms).toLocaleTimeString('da-DK', { hour: '2-digit', minute: '2-digit' })
}
function omTid(sek: number): string {
  const m = Math.max(1, Math.round(sek / 60))
  return m < 60 ? `${m} min` : `${Math.floor(m / 60)} t ${m % 60} min`
}
/** Den dæmpede side og hvor meget: +50 dæmper venstre 6 dB ("V −6 dB"), som i sonos-tray. */
function balanceTekst(b: number): string {
  if (b === 0) return 'midt'
  const side = b > 0 ? 'V' : 'H'
  if (Math.abs(b) >= 100) return `${side} slukket`
  return `${side} ${Math.round(20 * Math.log10((100 - Math.abs(b)) / 100))} dB`.replace('-', '−')
}
function underTekst(z: HusZone, koekkenMed: boolean): string {
  if (!z.online) return z.id === 'stuen' ? 'svarer ikke' : 'slukket'
  if (z.tv) return "tv'et"
  if (z.hus) return 'spiller med'
  if (z.spiller) return z.andet || 'spiller'
  if (z.foelger && z.med && !koekkenMed) return 'kræver køkkenet'
  return ''
}
const klem = (v: number, lo = 0, hi = 100) => Math.max(lo, Math.min(hi, v))

type Tilstand = { hus: HusStatus | null; spa: SpaStatus | null }
// Et tryk, der venter på at slå igennem: knappen viser et hjul, og der spørges hvert sekund.
type Venter = { noegle: string; opfyldt: (s: Tilstand) => boolean; siden: number }

export default function Lyd({ aktiv }: { aktiv: boolean }) {
  const [hus, setHus] = useState<HusStatus | null>(null)
  const husRef = useRef<HusStatus | null>(null)
  const [spa, setSpa] = useState<SpaStatus | null>(null)
  const [hentet, setHentet] = useState(0) // hvornår spaen blev hentet (sluk-tidspunktet regnes herfra)
  const [naas, setNaas] = useState<'ukendt' | 'ok' | 'ude'>('ukendt')
  const [venter, setVenter] = useState<Venter | null>(null)
  const venterRef = useRef<Venter | null>(null)
  const [besked, setBesked] = useState('')
  // Det, man selv har sat (lydstyrke, med, lydløs, balance), vises med det samme. Når kaldet er
  // sendt, og der er hentet en ny tilstand, er det serverens igen (`ryd`).
  const [lokal, setLokal] = useState<Record<string, number | boolean>>({})
  const lokalRef = useRef<Record<string, number | boolean>>({})
  const ryd = useRef(new Set<string>())
  const undervejs = useRef<Record<string, number>>({})
  const timer = useRef(0)

  const saetLokal = useCallback((k: string, v: number | boolean) => {
    lokalRef.current = { ...lokalRef.current, [k]: v }
    setLokal(lokalRef.current)
  }, [])

  const hent = useCallback(async () => {
    const [h, s] = await Promise.allSettled([husStatus(), spaStatus()])
    if (h.status === 'rejected' && s.status === 'rejected') {
      if (h.reason instanceof TvUnreachable) setNaas('ude')
      return
    }
    const ny: Tilstand = {
      hus: h.status === 'fulfilled' ? h.value : null,
      spa: s.status === 'fulfilled' ? s.value : null,
    }
    if (ny.hus) {
      husRef.current = ny.hus
      setHus(ny.hus)
    }
    if (ny.spa) setSpa(ny.spa)
    setHentet(Date.now())
    setNaas('ok')
    if (ryd.current.size) {
      const vaek = new Set(ryd.current)
      ryd.current.clear()
      lokalRef.current = Object.fromEntries(Object.entries(lokalRef.current).filter(([k]) => !vaek.has(k)))
      setLokal(lokalRef.current)
    }
    const v = venterRef.current
    if (v && (v.opfyldt(ny) || Date.now() - v.siden > 30_000)) {
      venterRef.current = null
      setVenter(null)
    }
  }, [])

  // Én kæde af opslag: koer() henter og planlægger det næste; et tryk (igen) rykker det frem.
  // Er et opslag allerede undervejs, planlægger det selv det næste.
  const aktivRef = useRef(aktiv)
  const skjult = useRef(false) // app'en/fanen ligger i baggrunden: ingen opslag
  const igang = useRef(false)
  const koerRef = useRef<() => void>(() => {})
  const koer = useCallback(async () => {
    window.clearTimeout(timer.current)
    if (igang.current) return
    igang.current = true
    try {
      await hent()
    } finally {
      igang.current = false
    }
    if (aktivRef.current && !skjult.current) timer.current = window.setTimeout(() => koerRef.current(), venterRef.current ? 1000 : 3000)
  }, [hent])
  useEffect(() => {
    koerRef.current = koer
  }, [koer])
  useEffect(() => {
    aktivRef.current = aktiv
    if (aktiv) timer.current = window.setTimeout(() => koerRef.current(), 0)
    return () => window.clearTimeout(timer.current)
  }, [aktiv])

  const igen = useCallback((ms = 300) => {
    window.clearTimeout(timer.current)
    timer.current = window.setTimeout(() => koerRef.current(), ms)
  }, [])

  // I baggrunden spørges der ikke. Android-app'ens WebView melder ikke altid visibilitychange,
  // så dens egne signaler (dkpod:baggrund/forgrund fra MainActivity) tæller også.
  useEffect(() => {
    const vis = () => {
      skjult.current = document.visibilityState !== 'visible'
      if (!skjult.current) igen(0)
    }
    const bag = () => {
      skjult.current = true
    }
    const frem = () => {
      skjult.current = false
      igen(0)
    }
    document.addEventListener('visibilitychange', vis)
    window.addEventListener('dkpod:baggrund', bag)
    window.addEventListener('dkpod:forgrund', frem)
    return () => {
      document.removeEventListener('visibilitychange', vis)
      window.removeEventListener('dkpod:baggrund', bag)
      window.removeEventListener('dkpod:forgrund', frem)
    }
  }, [igen])

  const vent = useCallback((v: Omit<Venter, 'siden'> | null) => {
    const ny = v ? { ...v, siden: Date.now() } : null
    venterRef.current = ny
    setVenter(ny)
  }, [])

  const fejl = useCallback((e: unknown) => {
    setBesked(e instanceof TvUnreachable ? "Lyd kan kun styres hjemme på wifi'en" : `Det gik ikke: ${e instanceof Error ? e.message : ''}`)
    window.setTimeout(() => setBesked(''), 5000)
  }, [])

  // Et kald, hvis lokale værdier (nøglerne) skal vises, til serveren har meldt dem.
  const send = useCallback(
    async (noegler: string[], kald: () => Promise<unknown>, ms = 400) => {
      for (const k of noegler) undervejs.current[k] = (undervejs.current[k] || 0) + 1
      try {
        await kald()
      } catch (e) {
        fejl(e)
      }
      for (const k of noegler) {
        undervejs.current[k] -= 1
        if (!undervejs.current[k]) ryd.current.add(k)
      }
      igen(ms)
    },
    [fejl, igen],
  )

  // ---------- Hele huset ----------
  const lydAf = (z: HusZone) => (lokal['lyd:' + z.id] as number | undefined) ?? z.lydstyrke
  // Zonerne, − / + virker på (samme regel som tv-helper): spiller huset, rummene i huset; ellers
  // dem, der spiller (aldrig tv'et); spiller intet, rummene, der er med.
  const aktive = (h: HusStatus) => {
    const kendt = h.zoner.filter((z) => z.online && z.lydstyrke != null)
    const i = kendt.filter((z) => z.hus)
    if (i.length) return i
    const s = kendt.filter((z) => z.spiller)
    return s.length ? s : kendt.filter((z) => z.med && !z.tv)
  }

  const spilPause = useCallback(() => {
    const h = husRef.current
    if (!h) return
    const stop = h.noget
    vent({ noegle: 'hus', opfyldt: (s) => !!s.hus && !s.hus.travl && (!!s.hus.fejl || s.hus.noget === !stop) })
    husKommando(stop ? { handling: 'stop_alt' } : { handling: 'spil' })
      .catch((e) => {
        vent(null)
        fejl(e)
      })
      .finally(() => igen(800))
  }, [vent, fejl, igen])

  const spil = useCallback(
    (felt: { kanal?: string; playliste?: string }, navn: string) => {
      vent({ noegle: 'hus', opfyldt: (s) => !!s.hus && !s.hus.travl && (!!s.hus.fejl || (s.hus.spiller && s.hus.kanal === navn)) })
      husKommando({ handling: 'spil', ...felt })
        .catch((e) => {
          vent(null)
          fejl(e)
        })
        .finally(() => igen(800))
    },
    [vent, fejl, igen],
  )

  // − og +: alle rum på samme lydstyrke, gennemsnittet ± 2 (vises med det samme; serveren gør det samme)
  const skru = useCallback(
    (delta: number) => {
      const h = husRef.current
      if (!h) return
      const ak = aktive(h)
      if (!ak.length) return
      const nu = ak.map((z) => (lokalRef.current['lyd:' + z.id] as number | undefined) ?? z.lydstyrke ?? 0)
      const ny = klem(Math.floor(nu.reduce((a, b) => a + b, 0) / nu.length + 0.5) + delta)
      for (const z of ak) saetLokal('lyd:' + z.id, ny)
      send(ak.map((z) => 'lyd:' + z.id), () => husKommando({ handling: 'lyd', delta }))
    },
    [saetLokal, send],
  )

  // Skyderne: kun den nyeste værdi pr. rum sendes; et kald ad gangen
  const ventende = useRef<Record<string, number>>({})
  const sender = useRef(false)
  const sendSkydere = useCallback(async () => {
    if (sender.current) return
    sender.current = true
    try {
      while (Object.keys(ventende.current).length) {
        const saet = ventende.current
        ventende.current = {}
        await send(Object.keys(saet).map((k) => 'lyd:' + k), () => husKommando({ handling: 'lyd', saet }), 600)
      }
    } finally {
      sender.current = false
    }
  }, [send])
  const skyder = (z: HusZone, v: number) => {
    saetLokal('lyd:' + z.id, v)
    ventende.current = { ...ventende.current, [z.id]: v }
    sendSkydere()
  }

  const skiftMed = (z: HusZone, med: boolean) => {
    saetLokal('med:' + z.id, !med)
    send(['med:' + z.id], () => husKommando({ handling: 'med', zone: z.id, til: !med }), 800)
  }
  const skiftMute = (z: HusZone, mute: boolean) => {
    saetLokal('mute:' + z.id, !mute)
    send(['mute:' + z.id], () => husKommando({ handling: 'mute', zone: z.id, til: !mute }))
  }
  // Balancen sendes først, når skyderen slippes: Music Assistant genstarter afspilningen ved hver
  // ændring (et kort hul i lyden)
  const sendBalance = (server: number | undefined) => {
    const b = lokalRef.current.balance as number | undefined
    if (b === undefined || b === server) return
    send(['balance'], () => husKommando({ handling: 'balance', vaerdi: b }), 1500)
  }

  // ---------- spaen ----------
  const spaHandling = useCallback(
    async (handling: 'spil' | 'stop' | 'timer', ekstra: Record<string, string | number> = {}) => {
      if (handling !== 'timer')
        vent({ noegle: 'spa', opfyldt: (s) => !!s.spa && !s.spa.travl && !!s.spa.spiller === (handling === 'spil') })
      try {
        await spaKommando(handling, ekstra)
      } catch (e) {
        vent(null)
        fejl(e)
      }
      igen(500)
    },
    [vent, fejl, igen],
  )
  const spaSkru = (fra: number, delta: number) => {
    saetLokal('spa', klem(((lokalRef.current.spa as number | undefined) ?? fra) + delta))
    send(['spa'], () => spaKommando(delta > 0 ? 'lyd_op' : 'lyd_ned'))
  }

  if (!aktiv) return null

  const h = hus
  const zoner = h?.zoner || []
  const ak = h ? aktive(h) : []
  const samlet = ak.length ? Math.round(ak.reduce((a, z) => a + (lydAf(z) ?? 0), 0) / ak.length) : null
  const medAf = (z: HusZone) => (lokal['med:' + z.id] as boolean | undefined) ?? z.med
  const muteAf = (z: HusZone) => (lokal['mute:' + z.id] as boolean | undefined) ?? z.mute
  const koekkenMed = zoner.some((z) => z.id === 'kokken' && medAf(z))
  const husVenter = venter?.noegle === 'hus' || !!h?.travl
  const playliste = !!h?.spiller && h.kilde === 'playliste'
  const sp = spa
  const spaLyd = (lokal.spa as number | undefined) ?? sp?.lydstyrke ?? null

  return (
    <section className="panel lyd">
      <div className="panel-head">
        <div>
          <h2>Lyd</h2>
          <p className="panel-sub">Hele huset og spaen</p>
        </div>
      </div>

      {naas === 'ude' && <p className="banner warn">📶 Lyd kan kun styres hjemme på wifi'en.</p>}
      {!h && !sp && naas !== 'ude' && <p className="muted">Henter fra HTPC …</p>}
      {besked && <p className="lyd-besked">{besked}</p>}

      {h && (
        <>
          <h3 className="lyd-hoved">
            <IkonHoejttaler size={18} /> Hele huset
          </h3>
          <div className={`lyd-kort hus ${h.spiller ? 'spiller' : ''}`}>
            {h.nede ? (
              <p className="muted">Music Assistant svarer ikke lige nu{h.fejl ? `: ${h.fejl}` : ''}.</p>
            ) : (
              <>
                <div className="lyd-top">
                  <span className="lyd-noimg"><IkonHoejttaler size={26} /></span>
                  <div className="lyd-tekst">
                    <b>{h.kanal}</b>
                    <span>
                      {husVenter
                        ? 'et øjeblik …'
                        : h.spiller
                          ? h.titel || 'spiller'
                          : h.noget
                            ? 'spiller ikke i Hele huset'
                            : `▶ spiller ${h.kanal}`}
                    </span>
                  </div>
                </div>
                <div className="lyd-knapper">
                  {/* ⏮ ⏭ står der altid (usynlige uden en playliste), så intet flytter sig */}
                  <button className={`lyd-lille ${playliste ? '' : 'usynlig'}`} onClick={() => send([], () => husKommando({ handling: 'forrige' }))} aria-label="Forrige" disabled={!playliste}>
                    <IkonForrige size={20} />
                  </button>
                  <button className="lyd-skru" onClick={() => skru(-2)} aria-label="Skru ned">−</button>
                  <button className="lyd-play" onClick={spilPause} disabled={husVenter} aria-label={h.noget ? 'Stop' : 'Spil'}>
                    {husVenter ? <span className="spinner" aria-hidden="true" /> : h.noget ? <IkonPause size={28} /> : <IkonPlay size={28} />}
                  </button>
                  <button className="lyd-skru" onClick={() => skru(2)} aria-label="Skru op">+</button>
                  <button className={`lyd-lille ${playliste ? '' : 'usynlig'}`} onClick={() => send([], () => husKommando({ handling: 'naeste' }))} aria-label="Næste" disabled={!playliste}>
                    <IkonNaeste size={20} />
                  </button>
                </div>
                <div className="lyd-niveau">
                  Lydstyrke <b>{samlet ?? '–'}</b>
                </div>

                <p className="lyd-label midt">Radio</p>
                <div className="lyd-chips">
                  {h.kanaler.map((k) => (
                    <button key={k} className={`qchip ${h.spiller && h.kilde === 'radio' && h.kanal === k ? 'on' : ''}`} onClick={() => spil({ kanal: k }, k)} disabled={husVenter}>
                      {kortNavn(k)}
                    </button>
                  ))}
                </div>
                {h.playlister.length > 0 && (
                  <>
                    <p className="lyd-label midt">Playlister</p>
                    <div className="lyd-chips">
                      {h.playlister.map((p) => (
                        <button key={p.uri} className={`qchip ${playliste && h.kanal === p.navn ? 'on' : ''}`} onClick={() => spil({ playliste: p.uri }, p.navn)} disabled={husVenter} title={p.navn}>
                          {p.navn}
                        </button>
                      ))}
                    </div>
                  </>
                )}
                {h.ytm && <p className="lyd-ytm">{h.ytm}</p>}

                <div className="hus-rum">
                  {zoner.map((z) => {
                    const med = medAf(z)
                    const mute = muteAf(z)
                    const v = lydAf(z)
                    const balance = (lokal.balance as number | undefined) ?? z.balance
                    return (
                      <div key={z.id} className="hus-zone">
                        <div className={`hus-raekke ${z.online ? '' : 'slukket'}`}>
                          <button
                            className={`hus-med ${med ? 'on' : ''}`}
                            onClick={() => skiftMed(z, med)}
                            aria-label={med ? `${z.navn} er med — tag ud` : `Tag ${z.navn} med`}
                            title={z.foelger ? 'Hænges på køkkenet' : undefined}
                          >
                            {med ? '✓' : ''}
                          </button>
                          <div className="hus-navn">
                            <b>{z.navn}</b>
                            <span>{underTekst(z, koekkenMed)}</span>
                          </div>
                          <button className={`hus-mute ${mute ? 'on' : ''}`} onClick={() => skiftMute(z, mute)} disabled={!z.online} aria-label={mute ? 'Slå lyden til' : 'Lydløs'}>
                            {mute ? <IkonLydloes size={20} /> : <IkonHoejttaler size={20} />}
                          </button>
                          <input
                            className="hus-skyder"
                            type="range"
                            min={0}
                            max={100}
                            value={v ?? 0}
                            disabled={!z.online || v == null}
                            onChange={(e) => skyder(z, Number(e.target.value))}
                            aria-label={`Lydstyrke ${z.navn}`}
                          />
                          <span className="hus-tal">{v ?? ''}</span>
                        </div>
                        {z.id === 'stuen' && balance !== undefined && (
                          <div className="hus-balance">
                            <span>Balance</span>
                            <input
                              type="range"
                              min={-100}
                              max={100}
                              step={2}
                              value={balance}
                              disabled={!z.online}
                              onChange={(e) => {
                                const b = Number(e.target.value)
                                saetLokal('balance', Math.abs(b) <= 4 ? 0 : b) // fanges i midten
                              }}
                              onPointerUp={() => sendBalance(z.balance)}
                              onKeyUp={() => sendBalance(z.balance)}
                              aria-label="Balance i stuen"
                            />
                            <button
                              onClick={() => {
                                saetLokal('balance', 0)
                                sendBalance(z.balance)
                              }}
                              title="Centrér"
                            >
                              {balanceTekst(balance)}
                            </button>
                          </div>
                        )}
                      </div>
                    )
                  })}
                </div>
                {h.fejl && <p className="lyd-fejl">Sidst gik det galt: {h.fejl}</p>}
              </>
            )}
          </div>
        </>
      )}

      {sp && (
        <>
          <h3 className="lyd-hoved">
            <IkonSpa size={18} /> Spaen
          </h3>
          <div className={`lyd-kort spa ${sp.spiller ? 'spiller' : ''}`}>
            <div className="lyd-top">
              <span className="lyd-noimg spa"><IkonSpa size={28} /></span>
              <div className="lyd-tekst">
                <b>{sp.spiller ? sp.kilde || sp.nummer || 'Spiller' : sp.spiller === undefined ? 'Forstærkeren svarer ikke' : 'Slukket'}</b>
                <span>
                  {venter?.noegle === 'spa'
                    ? 'et øjeblik …'
                    : sp.spiller
                      ? [sp.kilde && sp.nummer ? sp.nummer : null, sp.sluk_om ? `slukker kl. ${klokken(hentet + sp.sluk_om * 1000)} (om ${omTid(sp.sluk_om)})` : null]
                          .filter(Boolean)
                          .join(' · ') || 'spiller'
                      : sp.spiller === undefined
                        ? sp.fejl
                        : `▶ spiller ${sp.favorit}`}
                </span>
              </div>
            </div>
            {sp.spiller !== undefined && (
              <>
                <div className="lyd-knapper">
                  <button className="lyd-skru" onClick={() => spaSkru(sp.lydstyrke ?? 0, -2)} aria-label="Skru ned">−</button>
                  <button
                    className="lyd-play"
                    onClick={() => (sp.spiller ? spaHandling('stop') : spaHandling('spil', { favorit: sp.favorit || '', minutter: sp.minutter }))}
                    disabled={venter?.noegle === 'spa'}
                    aria-label={sp.spiller ? 'Sluk spaens musik' : 'Spil i spaen'}
                  >
                    {venter?.noegle === 'spa' ? <span className="spinner" aria-hidden="true" /> : sp.spiller ? <IkonStop size={24} /> : <IkonPlay size={28} />}
                  </button>
                  <button className="lyd-skru" onClick={() => spaSkru(sp.lydstyrke ?? 0, 2)} aria-label="Skru op">+</button>
                </div>
                <div className="lyd-niveau">
                  Lydstyrke <b>{spaLyd ?? '–'}</b>
                </div>
                <p className="lyd-label midt">Sluk efter</p>
                <div className="lyd-chips">
                  {(sp.valg || []).map((m) => (
                    <button key={m} className={`qchip ${m === sp.minutter ? 'on' : ''}`} onClick={() => spaHandling('timer', { minutter: m })}>
                      {varighed(m)}
                    </button>
                  ))}
                </div>
                <div className="lyd-chips">
                  {(sp.favoritter || []).map((f) => (
                    <button
                      key={f}
                      className={`qchip ${sp.spiller && sp.kilde === f ? 'on' : ''}`}
                      onClick={() => spaHandling('spil', { favorit: f, minutter: sp.minutter })}
                      disabled={venter?.noegle === 'spa'}
                      title={f}
                    >
                      {f}
                    </button>
                  ))}
                </div>
              </>
            )}
          </div>
        </>
      )}
    </section>
  )
}
