import type { Metadata } from "next";
import { DM_Sans, Fraunces, Geist_Mono } from "next/font/google";
import Script from "next/script";

import "./globals.css";

// "Next gen" pairing: soft Fraunces serif for titles, DM Sans for everything else.
const bodyFace = DM_Sans({
  variable: "--font-body-face",
  subsets: ["latin"],
});

const displayFace = Fraunces({
  variable: "--font-display-face",
  subsets: ["latin"],
});

const geistMono = Geist_Mono({
  variable: "--font-geist-mono",
  subsets: ["latin"],
});

export const metadata: Metadata = {
  title: "Contexo",
  description: "Personal information collection space",
  icons: {
    icon: [{ url: "/favicon-32.png", sizes: "32x32", type: "image/png" }],
    apple: [{ url: "/apple-touch-icon.png", sizes: "180x180", type: "image/png" }],
  },
};

const themeInitScript = `(function(){try{var k='contexo-theme';var t=localStorage.getItem(k);if(t!=='light'&&t!=='dark'){t=window.matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light';}if(t==='dark')document.documentElement.classList.add('dark');else document.documentElement.classList.remove('dark');}catch(e){}})();`;

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html
      lang="en"
      suppressHydrationWarning
      className={`${bodyFace.variable} ${displayFace.variable} ${geistMono.variable} h-full antialiased`}
    >
      <body suppressHydrationWarning className="flex h-full min-h-full flex-col text-foreground">
        <Script id="contexo-theme-init" strategy="beforeInteractive">
          {themeInitScript}
        </Script>
        {children}
      </body>
    </html>
  );
}
