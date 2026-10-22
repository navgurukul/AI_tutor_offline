import { useEffect, useState } from 'react';

export const MASCOT = { width: 1086, height: 428, top: 60 };
export const FRAME = { width: 1366, height: 768 };

export function fitOf(width: number, height: number): number {
  return Math.max(0.75, Math.min(1.25, width / FRAME.width, height / FRAME.height));
}

export function useStageFit(): number {
  const [fit, setFit] = useState(() =>
    typeof window !== 'undefined'
      ? fitOf(window.innerWidth, window.innerHeight)
      : 1
  );

  useEffect(() => {
    const update = () => {
      const f = fitOf(window.innerWidth, window.innerHeight);
      setFit(f);
      document.documentElement.style.setProperty('--stage-fit', String(f));
    };
    update();
    window.addEventListener('resize', update);
    return () => window.removeEventListener('resize', update);
  }, []);

  return fit;
}
