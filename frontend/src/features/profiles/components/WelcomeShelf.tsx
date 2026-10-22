import styles from '../pages/WelcomePage.module.css'

// A face on a thing, not a character: it blinks but never follows the
// pointer (MOTION.md 6). Drawn at 0,0 and placed with `at`.
function Face({ at, scale, delay }: { at: [number, number]; scale: number; delay: number }) {
  return (
    <g transform={`translate(${at[0]} ${at[1]}) scale(${scale})`}>
      <g className={styles.faceEyes} style={{ animationDelay: `${delay}ms` }}>
        <rect x="-12" y="-8" width="8" height="14" rx="4" fill="var(--ink)" />
        <rect x="4" y="-8" width="8" height="14" rx="4" fill="var(--ink)" />
        <circle cx="-9.5" cy="-4.5" r="1.6" fill="var(--white)" />
        <circle cx="6.5" cy="-4.5" r="1.6" fill="var(--white)" />
      </g>
      <path d="M-6 10 Q0 15 6 10" fill="none" stroke="var(--ink)" strokeWidth="3" strokeLinecap="round" />
    </g>
  )
}

// The picture on the centred Welcome: a shelf of school books along the
// bottom of the window, with the things the books are about standing on
// them. Flat, like the avatars: no outlines, a darker shade of each colour
// for spines, tint bands for detail (MOTION.md 6).
export default function WelcomeShelf({ className }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 -12 1920 440" aria-hidden="true" data-inspect="WelcomeShelf">
      <g className={`${styles.group} ${styles.group1}`}>
        <path className={styles.spark} d="M221 68 Q221 84 237 84 Q221 84 221 100 Q221 84 205 84 Q221 84 221 68 Z" opacity="0.6" />
        <circle className={styles.spark} cx="20" cy="236" r="10" opacity="0.5" />

        {/* Books lying flat, with a set square for Maths */}
        <rect x="20" y="376" width="250" height="48" rx="12" fill="var(--coral)" />
        <rect x="40" y="376" width="14" height="48" fill="#E5503F" />
        <rect x="236" y="384" width="24" height="32" rx="6" fill="#FFF1E6" />
        <rect x="44" y="335" width="218" height="41" rx="12" fill="var(--blue)" />
        <rect x="234" y="335" width="12" height="41" fill="#4766D6" />
        <rect x="54" y="342" width="22" height="27" rx="6" fill="var(--blue-tint)" />
        <rect x="30" y="297" width="206" height="38" rx="12" fill="var(--green)" />
        <rect x="50" y="297" width="12" height="38" fill="#559A00" />
        <rect x="204" y="303" width="22" height="26" rx="6" fill="var(--green-tint)" />
        <g className={`${styles.jig} ${styles.jig1}`}>
          <path d="M63 133l32 128 128-33z" fill="var(--blue)" stroke="var(--blue)" strokeWidth="16" strokeLinejoin="round" />
          <path d="M98 182l13 49 48-13z" fill="#A9BCFA" stroke="#A9BCFA" strokeWidth="6" strokeLinejoin="round" />
          <path
            d="M116 255l-3-11M138 250l-2-7M159 244l-3-11M180 239l-2-7M201 233l-3-11"
            fill="none"
            stroke="var(--blue-tint)"
            strokeWidth="5"
            strokeLinecap="round"
          />
        </g>

        {/* Books standing up, with a magnet for Science */}
        <rect x="305" y="173" width="65" height="251" rx="10" fill="var(--orange)" />
        <rect x="305" y="198" width="65" height="16" fill="var(--orange-tint)" />
        <rect x="305" y="384" width="65" height="14" fill="var(--orange-tint)" />
        <rect x="370" y="218" width="52" height="206" rx="10" fill="var(--blue)" />
        <rect x="370" y="242" width="52" height="15" fill="var(--blue-tint)" />
        <rect x="422" y="150" width="73" height="274" rx="10" fill="var(--green)" />
        <rect x="422" y="182" width="73" height="15" fill="var(--green-tint)" />
        <rect x="422" y="380" width="73" height="13" fill="var(--green-tint)" />
        <path className={styles.ray} d="M264 24l9 17M291 17l-1 18M326 4l10 16M353-2l-1 17" strokeWidth="7" />
        <g className={`${styles.jig} ${styles.jig2}`}>
          <g transform="translate(345 117) rotate(-15)">
            <path fill="var(--green)" d="M-54-74h34V0a20 20 0 0 0 40 0v-74h34V0a54 54 0 0 1-108 0z" />
            <path fill="var(--white)" d="M-54-74h34v24h-34zM20-74h34v24H20z" />
          </g>
        </g>
      </g>

      <g className={`${styles.group} ${styles.group2}`}>
        <path
          className={styles.spark}
          d="M788 88 Q788 100 800 100 Q788 100 788 112 Q788 100 776 100 Q788 100 788 88 Z M1168 52 Q1168 70 1186 70 Q1168 70 1168 88 Q1168 70 1150 70 Q1168 70 1168 52 Z"
          opacity="0.6"
        />
        <g className={styles.spark} opacity="0.5">
          <circle cx="604" cy="236" r="10" />
          <circle cx="826" cy="206" r="10" />
          <circle cx="1262" cy="190" r="10" />
        </g>

        {/* A clay pot, with a face */}
        <path fill="var(--orange)" d="M557 343c-17 12-25 32-21 49 4 18 16 32 26 32h36c10 0 22-14 26-32 4-17-4-37-21-49z" />
        <rect x="549" y="327" width="62" height="16" rx="8" fill="var(--orange-tint)" />
        <path d="M540 404q40 12 80 0" fill="none" stroke="#E06A00" strokeWidth="8" strokeLinecap="round" />
        <Face at={[580, 378]} scale={2.1} delay={-1700} />

        {/* Social Science: a globe with a face, drifting over the open book */}
        <path className={styles.ray} d="M960 242v44M872 250l22 34M1048 250l-22 34" strokeWidth="8" />
        <g className={styles.drift}>
          <g className={`${styles.jig} ${styles.jig3}`}>
            <circle cx="960" cy="150" r="76" fill="var(--orange)" />
            <g transform="translate(960 150) scale(0.576) translate(-533 -318)">
              <g fill="var(--orange-tint)">
                <path d="M455 262c15-27 85-30 103 13 8 25-18 40-40 37-6 10-23 12-40 6-18-13-26-33-23-56z" />
                <path d="M560 352c20-12 65-7 68 23 0 20-28 27-50 21-10-11-18-28-18-44z" />
              </g>
              <path stroke="var(--white)" strokeWidth="15" strokeLinecap="round" fill="none" d="M584 212q34 16 46 51" />
            </g>
            <Face at={[948, 182]} scale={2.3} delay={-200} />
          </g>
        </g>
        <path fill="#2E3446" d="M654 300v118c112-18 230-16 306 6 76-22 194-24 306-6V300z" />
        <path fill="var(--white)" d="M674 282c92-20 208-18 286 10 78-28 194-30 286-10v114c-92-18-208-16-286 14-78-30-194-32-286-14z" />
        <path d="M960 292v118" stroke="#E5E5E5" strokeWidth="5" strokeLinecap="round" />
        <path
          fill="none"
          stroke="#E5E5E5"
          strokeWidth="7"
          strokeLinecap="round"
          d="M726 310q94-16 184 6M726 338q94-16 184 5M726 366q60-10 120-3M1010 316q90-22 184-6M1010 343q90-21 184-5M1074 363q60-6 120 3"
        />
      </g>

      <g className={`${styles.group} ${styles.group3}`}>
        <path className={styles.spark} d="M1618 50 Q1618 68 1636 68 Q1618 68 1618 86 Q1618 68 1600 68 Q1618 68 1618 50 Z" opacity="0.6" />
        <circle cx="1612" cy="236" r="12" fill="var(--orange-tint)" />

        {/* More standing books, with Hindi and English letters for Languages */}
        <rect x="1305" y="202" width="60" height="222" rx="10" fill="var(--coral)" />
        <rect x="1305" y="228" width="60" height="16" fill="var(--coral-tint)" />
        <rect x="1365" y="160" width="70" height="264" rx="10" fill="var(--blue)" />
        <rect x="1365" y="190" width="70" height="15" fill="var(--blue-tint)" />
        <rect x="1365" y="384" width="70" height="13" fill="var(--blue-tint)" />
        <rect x="1435" y="233" width="53" height="191" rx="10" fill="var(--orange)" />
        <rect x="1435" y="258" width="53" height="15" fill="var(--orange-tint)" />
        <rect x="1488" y="183" width="65" height="241" rx="10" fill="var(--green)" />
        <rect x="1488" y="214" width="65" height="15" fill="var(--green-tint)" />
        <g className={`${styles.jig} ${styles.jig2}`}>
          <g transform="translate(1396 100) rotate(7)">
            <rect x="-52" y="-52" width="104" height="104" rx="22" fill="var(--coral)" />
            <text className={styles.letter} x="0" y="18" fontSize="56" textAnchor="middle" fill="var(--white)">
              अ
            </text>
          </g>
        </g>
        <g className={`${styles.jig} ${styles.jig3}`}>
          <g transform="translate(1508 131) rotate(-8)">
            <rect x="-44" y="-44" width="88" height="88" rx="20" fill="var(--coral-tint)" />
            <text className={styles.letter} x="0" y="13" fontSize="37" textAnchor="middle" fill="#E5503F">
              Aa
            </text>
          </g>
        </g>

        {/* The other flat pile, with a leaf for Science */}
        <rect x="1643" y="376" width="257" height="48" rx="12" fill="var(--blue)" />
        <rect x="1866" y="376" width="14" height="48" fill="#4766D6" />
        <rect x="1655" y="386" width="24" height="28" rx="6" fill="var(--blue-tint)" />
        <rect x="1663" y="335" width="219" height="41" rx="12" fill="var(--orange)" />
        <rect x="1683" y="335" width="12" height="41" fill="#E06A00" />
        <rect x="1852" y="343" width="22" height="25" rx="6" fill="var(--orange-tint)" />
        <rect x="1675" y="297" width="200" height="38" rx="12" fill="var(--coral)" />
        <rect x="1845" y="297" width="12" height="38" fill="#E5503F" />
        <rect x="1687" y="304" width="22" height="24" rx="6" fill="#FFF1E6" />
        <g className={`${styles.jig} ${styles.jig1}`}>
          <g transform="translate(1705 236) scale(0.72) translate(-716 -722)">
            <path fill="var(--green)" d="M716 722c6-82 74-152 222-154 7 82-58 167-222 154z" />
            <path fill="none" stroke="#3F7A00" strokeWidth="12" strokeLinecap="round" d="M700 744l220-160M795 668l-10-50M853 629l25 43" />
          </g>
        </g>
      </g>
    </svg>
  )
}
