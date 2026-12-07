import type { Config } from "tailwindcss";

const config: Config = {
  darkMode: "class",
  content: [
    "./src/pages/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/components/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/app/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  theme: {
    extend: {
      colors: {
        border: "hsl(var(--border))",
        background: "hsl(var(--background))",
        foreground: "hsl(var(--foreground))",
        card: "hsl(var(--card))",
        "card-foreground": "hsl(var(--card-foreground))",
        primary: "hsl(var(--primary))",
        "primary-foreground": "hsl(var(--primary-foreground))",
        "accent-warm": "hsl(var(--accent-warm))",
        rail: "hsl(var(--rail))",
        "rail-foreground": "hsl(var(--rail-foreground))",
        "surface-subtle": "hsl(var(--surface-subtle))",
        muted: "hsl(var(--muted))",
        "muted-foreground": "hsl(var(--muted-foreground))",
        destructive: "hsl(var(--destructive))",
      },
      boxShadow: {
        sheet: "0 1px 2px rgba(20, 28, 24, 0.04), 0 4px 12px -4px rgba(20, 28, 24, 0.05)",
      },
    },
  },
  plugins: [],
};

export default config;
