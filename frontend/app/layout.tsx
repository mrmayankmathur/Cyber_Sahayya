import type { Metadata, Viewport } from "next";
import "@fontsource-variable/dm-sans/wght.css";
import "./globals.css";

export const metadata: Metadata = {
  title: "Nagrik Saathi · Income certificate",
  description: "Prepare your Burari income-certificate draft in your own words.",
};
export const viewport: Viewport = { width: "device-width", initialScale: 1, themeColor: "#f8f8f4" };
export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en"><body>{children}</body></html>;
}
