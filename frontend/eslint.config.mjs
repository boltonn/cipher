import nextVitals from "eslint-config-next/core-web-vitals";
import nextTs from "eslint-config-next/typescript";
import { defineConfig, globalIgnores } from "eslint/config";

const eslintConfig = defineConfig([
  ...nextVitals,
  ...nextTs,
  {
    rules: {
      "import/no-anonymous-default-export": "off",
      "import/prefer-default-export": "off",
      // React Compiler isn't enabled (next.config.ts); TanStack's useVirtualizer is fine without it.
      "react-hooks/incompatible-library": "off",
      "@typescript-eslint/no-unused-vars": [
        "warn",
        { argsIgnorePattern: "^_", varsIgnorePattern: "^_", ignoreRestSiblings: true },
      ],
    },
  },
  globalIgnores([
    // Default ignores of eslint-config-next:
    ".next/**",
    "out/**",
    "build/**",
    "next-env.d.ts",
    // pdf.js worker + data copied from node_modules (scripts/copy-pdfjs-assets.mjs)
    "public/pdfjs/**",
  ]),
]);

export default eslintConfig;
