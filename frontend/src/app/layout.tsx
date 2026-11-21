import type { Metadata } from 'next'
import './globals.css'

export const metadata: Metadata = {
  title: {
    template: '%s | NetMind',
    default: 'NetMind - Network Intelligence Platform',
  },
  description:
    'Autonomous telecom network intelligence and incident resolution platform. ' +
    'Real-time anomaly detection, root cause analysis, and AI-assisted investigation.',
  keywords: ['network operations', 'NOC', 'anomaly detection', 'incident management', 'telecom'],
  robots: {
    index: false,    // Enterprise product - not for public indexing
    follow: false,
  },
  icons: {
    icon: [
      { url: '/favicon.ico', sizes: 'any' },
      { url: '/icon.svg', type: 'image/svg+xml' },
    ],
  },
}

export default function RootLayout({
  children,
}: {
  children: React.ReactNode
}) {
  return (
    <html lang="en" suppressHydrationWarning>
      <head>
        <meta charSet="utf-8" />
        <meta name="viewport" content="width=device-width, initial-scale=1" />
        <link rel="preconnect" href="https://fonts.googleapis.com" />
        <link rel="preconnect" href="https://fonts.gstatic.com" crossOrigin="anonymous" />
      </head>
      <body>
        {children}
      </body>
    </html>
  )
}
