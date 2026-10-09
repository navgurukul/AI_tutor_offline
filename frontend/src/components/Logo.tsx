import { messages } from '@/constants/messages';

export function LogoMark() {
  return (
    <svg className="logo-mark" viewBox="0 0 32 32" aria-hidden="true">
      <rect width="32" height="32" rx="9" />
      <path d="M7.5 10.5c2.8-1 5.6-.7 8.5 1.3 2.9-2 5.7-2.3 8.5-1.3v11.2c-2.8-1-5.6-.7-8.5 1.3-2.9-2-5.7-2.3-8.5-1.3z" />
      <path d="M16 11.8v11.2" />
    </svg>
  );
}

export function Logo() {
  return (
    <span className="logo">
      <LogoMark />
      <span className="logo-name">{messages.common.appName}</span>
    </span>
  );
}
