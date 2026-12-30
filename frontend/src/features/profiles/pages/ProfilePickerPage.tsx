import { Plus } from 'lucide-react';
import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type CSSProperties,
} from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import AppVersion from '../../../shared/components/AppVersion';
import Mascot from '../../../shared/components/Mascot';
import { useSay } from '../../../shared/hooks/useSay';
import { animalOf } from '../../../shared/utils/animals';
import { Figure, type AvatarAct } from '../components/Avatar';
import UpdateBanner from '../components/UpdateBanner';
import { useProfileStore } from '../profileStore';
import type { UserProfile } from '../profileTypes';
import styles from './ProfilePickerPage.module.css';

// ---------- The hill geometry from prototype (MOTION.md 5.7) ----------
type Pt = [number, number];
type Edge = Pt[];
const ridge: Edge = [
  [-40, 220],
  [200, 90],
  [480, 52],
  [683, 52],
  [886, 52],
  [1166, 90],
  [1406, 220],
];
const steps: Record<1 | 2, Edge> = {
  1: [
    [-40, 268],
    [220, 170],
    [470, 150],
    [683, 150],
    [896, 150],
    [1146, 170],
    [1406, 268],
  ],
  2: [
    [-40, 320],
    [220, 238],
    [470, 222],
    [683, 222],
    [896, 222],
    [1146, 238],
    [1406, 320],
  ],
};
const hillHeight = { 1: 330, 2: 380 };

const curve = (edge: Edge) => {
  const start = edge[0] ?? [-40, 220];
  const rest = edge.slice(1);
  const part1 = rest.slice(0, 3).map((p) => `${p[0]} ${p[1]}`).join(' ');
  const part2 = rest.slice(3).map((p) => `${p[0]} ${p[1]}`).join(' ');
  return `${start[0]} ${start[1]} C${part1} C${part2}`;
};
const band = (edge: Edge, bottom: number) => `M-40 ${bottom} L${curve(edge)} L1406 ${bottom} Z`;

function heightAt(edge: Edge, x: number): number {
  const point = (a: Pt, b: Pt, c: Pt, d: Pt, t: number): [number, number] => {
    const px =
      (1 - t) ** 3 * a[0] +
      3 * (1 - t) ** 2 * t * b[0] +
      3 * (1 - t) * t ** 2 * c[0] +
      t ** 3 * d[0];
    const py =
      (1 - t) ** 3 * a[1] +
      3 * (1 - t) ** 2 * t * b[1] +
      3 * (1 - t) * t ** 2 * c[1] +
      t ** 3 * d[1];
    return [px, py];
  };

  const defaultY = edge[0]?.[1] ?? 220;
  let best = { gap: Infinity, y: defaultY };
  const segs = [edge.slice(0, 4), edge.slice(3, 7)];
  for (const seg of segs) {
    if (seg.length < 4) continue;
    const a = seg[0]!;
    const b = seg[1]!;
    const c = seg[2]!;
    const d = seg[3]!;
    for (let step = 0; step <= 48; step++) {
      const [px, py] = point(a, b, c, d, step / 48);
      if (Math.abs(px - x) < best.gap) {
        best = { gap: Math.abs(px - x), y: py };
      }
    }
  }
  return best.y;
}

function Hill({ rows }: { rows: 1 | 2 }) {
  const height = hillHeight[rows];
  const box = {
    viewBox: `0 0 1366 ${height}`,
    preserveAspectRatio: 'none',
    'aria-hidden': true,
  } as const;
  return (
    <>
      <svg
        className={`${styles.hill} ${styles.hillBack}`}
        style={{ '--hill': height } as CSSProperties}
        {...box}
      >
        <path d={band(ridge, height)} fill="var(--green-tint)" />
      </svg>
      <svg
        className={`${styles.hill} ${styles.hillFront}`}
        style={{ '--hill': height } as CSSProperties}
        {...box}
      >
        <path d={band(steps[rows], height)} fill="#DCEFC6" />
        <g fill="var(--green)">
          <circle cx="190" cy={height - 40} r="5" />
          <circle cx="700" cy={height - 24} r="4" />
          <circle cx="1240" cy={height - 60} r="5" />
        </g>
      </svg>
    </>
  );
}

function useSize<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  const [size, setSize] = useState({
    width: typeof window !== 'undefined' ? window.innerWidth : 1366,
    height: typeof window !== 'undefined' ? window.innerHeight : 768,
  });
  useLayoutEffect(() => {
    const element = ref.current;
    if (!element) return;
    const observer = new ResizeObserver(() =>
      setSize({ width: element.clientWidth, height: element.clientHeight }),
    );
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  return [ref, size] as const;
}

type Spot = { x: number; y: number; size: number; row: 'back' | 'front' };

type FlightState = {
  profile: UserProfile;
  from: { x: number; y: number; size: number };
  inFlight: boolean;
};

export default function ProfilePickerPage() {
  const { profiles, setActiveProfile } = useProfileStore();
  const navigate = useNavigate();
  const location = useLocation();
  const isReturning = (location.state as { from?: string } | null)?.from === 'chat';

  const [main, size] = useSize<HTMLElement>();
  const [hovered, setHovered] = useState<string | null>(null);
  const [picked, setPicked] = useState<string | null>(null);
  const [acts, setActs] = useState<Record<string, AvatarAct>>({});
  const [flight, setFlight] = useState<FlightState | null>(null);
  const count = useRef(0);
  const speak = useSay();

  useEffect(() => {
    const timer = setTimeout(() => {
      speak('Who’s learning today?');
    }, 400);
    return () => clearTimeout(timer);
  }, [speak]);

  const fit = Math.max(0.65, Math.min(size.width / 1366, size.height / 768, 1));

  const slots = [...profiles.map((p) => p.id), 'new'];
  const rows: 1 | 2 = slots.length > 5 ? 2 : 1;
  const backCount = rows === 2 ? Math.ceil(slots.length / 2) : slots.length;
  const frontCount = slots.length - backCount;
  const centre = size.width / 2;

  const across = (gap: number) =>
    slots.map((_, index) => {
      const front = index >= backCount;
      const inRow = front ? frontCount : backCount;
      const place = front ? index - backCount : index;
      const nudge =
        rows === 2 && frontCount === backCount ? (front ? gap / 4 : -gap / 4) : 0;
      return centre + (place - (inRow - 1) / 2) * gap + nudge;
    });

  const gap = Math.min(200 * fit, (size.width - 360 * fit) / backCount);
  const hillTop = size.height - hillHeight[rows] * fit;
  const units = (x: number) => (x / size.width) * 1366;
  const backSize = Math.min((rows === 2 ? 104 : 124) * fit, gap * 0.7);
  const frontSize = Math.min(116 * fit, gap * 0.75);
  const xs = across(gap);
  const shift = Math.max(0, Math.max(...xs) + 300 * fit - size.width);
  const spots: Spot[] = xs.map((raw, index) => {
    const x = raw - shift;
    const front = index >= backCount;
    return {
      x,
      y: hillTop + heightAt(front ? steps[rows] : ridge, units(x)) * fit,
      size: front ? frontSize : backSize,
      row: front ? 'front' : 'back',
    };
  });

  const scale = 0.38 * fit;
  const mascotX = Math.min(
    Math.max(...spots.map((item) => item.x)) + 170 * fit,
    size.width - 200 * fit,
  );
  const mascotBase =
    hillTop + heightAt(ridge, units(mascotX)) * fit + (428 - 250) * scale;
  const mascot = { x: mascotX, base: mascotBase, scale };

  const [leaving, setLeaving] = useState<'chat' | 'new' | null>(null);

  const handlePick = (profile: UserProfile, e: React.MouseEvent<HTMLButtonElement>) => {
    if (leaving || picked) return;
    setPicked(profile.id);
    setActs((old) => ({
      ...old,
      [profile.id]: { kind: 'hop', n: ++count.current },
    }));

    const btn = e.currentTarget;
    const fig = (btn.querySelector(`.${styles.figure}`) as HTMLElement) || btn;
    const rect = fig.getBoundingClientRect();
    const origin = {
      x: rect.left,
      y: rect.top,
      size: rect.width || rect.height || 100,
    };

    window.setTimeout(() => {
      setFlight({
        profile,
        from: origin,
        inFlight: false,
      });
      setLeaving('chat');

      requestAnimationFrame(() => {
        requestAnimationFrame(() => {
          setFlight((curr) => (curr ? { ...curr, inFlight: true } : null));
        });
      });

      window.setTimeout(() => {
        setActiveProfile(profile);
        navigate('/chat', { state: { arrive: 'picker' } });
      }, 720);
    }, 560);
  };

  const handleNewProfile = () => {
    if (leaving || picked) return;
    setLeaving('new');
    setTimeout(() => {
      navigate('/new-profile', { state: { arrive: 'picker' } });
    }, 450);
  };

  const slotStyle = ({ x, y, size: avatar }: Spot) =>
    ({
      left: x,
      top: y,
      '--avatar': `${avatar}px`,
    }) as CSSProperties;

  const slotClass = (item: Spot, isFlyingItem: boolean = false) =>
    `${styles.slot} ${item.row === 'front' ? styles.front : styles.back} ${isFlyingItem ? styles.pickedSlot : ''}`;
  const last = slots.length - 1;

  return (
    <main
      ref={main}
      className={[
        styles.picker,
        leaving && styles.leaving,
        isReturning && styles.returning,
      ]
        .filter(Boolean)
        .join(' ')}
      style={{ '--slot': `${gap}px`, '--stage-fit': fit } as CSSProperties}
      data-inspect="ProfilePicker"
    >
      <h1 className={`display-l ${styles.title}`}>Who&rsquo;s Learning Today? (updated to 1.1.1)</h1>

      {/* Which release this is, in the top right corner, so a tester can name it. */}
      <AppVersion className={styles.version} />

      {/* A downloaded update, offered here only, never inside a lesson (#149). */}
      {!leaving && <UpdateBanner />}

      {/* Mascot placed on the far right of the hill, behind the hill curves */}
      <div
        className={styles.mascotSpot}
        style={{
          left: mascot.x - (1086 * mascot.scale) / 2,
          top: mascot.base - 428 * mascot.scale,
          width: 1086 * mascot.scale,
          height: 428 * mascot.scale,
        }}
        aria-hidden="true"
      >
        <Mascot tone="purple" face={true} mood="idle" />
      </div>

      <Hill rows={rows} />

      <ul className={styles.slots}>
        {profiles.map((profile, index) => {
          const animal = animalOf(profile.animalId);
          const spot = spots[index] ?? { x: 0, y: 0, size: 100, row: 'back' };
          const isFlyingItem = flight !== null && flight.profile.id === profile.id;
          return (
            <li
              key={profile.id}
              className={slotClass(spot, isFlyingItem)}
              style={slotStyle(spot)}
            >
              <button
                type="button"
                className={[
                  styles.profile,
                  (picked === profile.id || hovered === profile.id) && styles.watched,
                ]
                  .filter(Boolean)
                  .join(' ')}
                onClick={(e) => handlePick(profile, e)}
                onPointerEnter={() => setHovered(profile.id)}
                onPointerLeave={() => setHovered(null)}
                aria-label={`${profile.name}, Class ${profile.classNum}`}
                data-inspect="PickerProfile"
              >
                <span className={styles.figure}>
                  <Figure
                    animal={animal}
                    badge={false}
                    mood={picked === profile.id ? 'happy' : 'idle'}
                    act={acts[profile.id]}
                  />
                </span>
                <span className={styles.label} aria-hidden="true">
                  <span className={`title ${styles.name}`}>{profile.name}</span>
                  <span className={`caption ${styles.class}`}>
                    Class {profile.classNum}
                  </span>
                </span>
              </button>
            </li>
          );
        })}
        <li
          key="new"
          className={slotClass(spots[last] ?? { x: 0, y: 0, size: 100, row: 'front' })}
          style={slotStyle(spots[last] ?? { x: 0, y: 0, size: 100, row: 'front' })}
        >
          <button
            type="button"
            className={`${styles.profile} ${styles.add}`}
            onClick={handleNewProfile}
            data-inspect="NewProfile"
          >
            <span className={styles.figure}>
              <svg className={styles.mound} viewBox="0 0 120 120" aria-hidden="true">
                <path
                  className={styles.dash}
                  d="M10 134 C12 78 32 38 60 38 C88 38 108 78 110 134"
                />
                <g className={styles.plus}>
                  <Plus
                    x="44"
                    y="58"
                    width="32"
                    height="32"
                    strokeWidth={2.4}
                  />
                </g>
              </svg>
            </span>
            <span className={styles.label}>
              <span className={`title ${styles.name}`}>New Profile</span>
            </span>
          </button>
        </li>
      </ul>

      {flight && (
        <div
          className={styles.flightStage}
          style={{
            left: flight.from.x,
            top: flight.from.y,
            width: flight.from.size,
            height: flight.from.size,
          }}
          aria-hidden="true"
        >
          <div
            className={[styles.flightX, flight.inFlight && styles.flyingX].filter(Boolean).join(' ')}
            style={{
              '--flight-target-x': `${24 - flight.from.x}px`,
            } as CSSProperties}
          >
            <div
              className={[styles.flightY, flight.inFlight && styles.flyingY].filter(Boolean).join(' ')}
              style={{
                '--flight-target-y': `${(typeof window !== 'undefined' ? window.innerHeight - 76 : 692) - flight.from.y}px`,
              } as CSSProperties}
            >
              <div
                className={[styles.flightFlip, flight.inFlight && styles.flyingFlip].filter(Boolean).join(' ')}
                style={{
                  '--flight-scale': `${40 / flight.from.size}`,
                } as CSSProperties}
              >
                <div className={styles.flipFront}>
                  <Figure
                    animal={animalOf(flight.profile.animalId)}
                    badge={false}
                    mood="happy"
                  />
                </div>
                <div className={styles.flipBack}>
                  <Figure
                    animal={animalOf(flight.profile.animalId)}
                    badge={true}
                    mood="happy"
                  />
                </div>
              </div>
            </div>
          </div>
        </div>
      )}
    </main>
  );
}
