import { lazy, Suspense } from 'react';
import { Outlet } from 'react-router-dom';
import styles from './ScreenLayout.module.css';

// The developer panel (models and network), in development builds only: a built app does not
// even contain its code.
const DevInfo = import.meta.env.DEV ? lazy(() => import('../shared/components/DevInfo')) : null;

export function ScreenLayout() {
  return (
    <div className={styles.layout}>
      <div className={styles.screen}>
        <Outlet />
      </div>
      {DevInfo && (
        <Suspense fallback={null}>
          <DevInfo />
        </Suspense>
      )}
    </div>
  );
}

export default ScreenLayout;
