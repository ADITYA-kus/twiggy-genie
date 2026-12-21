import "./globals.css";

export const metadata = {
  title: "Twiggy Genie · Food finder",
  description: "Search menus by diet, budget and time.",
};

export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
