import { useEffect, useState } from 'react';
import QRCode from 'qrcode';

export default function QrCodeDisplay({ value, size = 180 }) {
  const [dataUrl, setDataUrl] = useState('');

  useEffect(() => {
    let active = true;
    if (!value) return undefined;
    QRCode.toDataURL(value, {
      width: size,
      margin: 1,
      color: { dark: '#0f223d', light: '#ffffff' },
    })
      .then((url) => {
        if (active) setDataUrl(url);
      })
      .catch(() => {
        if (active) setDataUrl('');
      });
    return () => {
      active = false;
    };
  }, [value, size]);

  if (!dataUrl) {
    return (
      <div
        style={{
          width: size,
          height: size,
          border: '1px solid #e2e8f0',
          borderRadius: 8,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          color: '#64748b',
          fontSize: 12,
        }}
      >
        Generating QR…
      </div>
    );
  }

  return (
    <img
      src={dataUrl}
      width={size}
      height={size}
      alt={`Proof of Warmth QR code for ${value}`}
      style={{ border: '1px solid #e2e8f0', borderRadius: 8, padding: 6, background: '#fff' }}
    />
  );
}
