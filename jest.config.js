/** @type {import('jest').Config} */
const tsJestTransform = (jsx) => ({
  "^.+\\.tsx?$": [
    "ts-jest",
    {
      tsconfig: {
        module: "commonjs",
        moduleResolution: "node",
        target: "ES2017",
        esModuleInterop: true,
        isolatedModules: true,
        strict: false,
        jsx,
        ignoreDeprecations: "6.0",
      },
    },
  ],
});

module.exports = {
  projects: [
    {
      displayName: "unit",
      testEnvironment: "node",
      roots: [
        "<rootDir>/uis/talent-pipeline-tracker",
        "<rootDir>/uis/backoffice",
      ],
      testMatch: ["**/__tests__/**/*.test.ts"],
      transform: tsJestTransform("react-jsx"),
      moduleNameMapper: {
        "^@/(.*)$": "<rootDir>/uis/talent-pipeline-tracker/$1",
      },
      clearMocks: true,
    },
    {
      displayName: "backoffice-ui",
      testEnvironment: "jsdom",
      roots: ["<rootDir>/uis/backoffice"],
      testMatch: [
        "**/components/**/__tests__/**/*.test.tsx",
        "**/hooks/__tests__/**/*.test.tsx",
      ],
      setupFilesAfterEnv: ["<rootDir>/jest.setup.js"],
      transform: tsJestTransform("react-jsx"),
      moduleNameMapper: {
        "^@/(.*)$": "<rootDir>/uis/backoffice/$1",
        // The app resolves React from its own node_modules; keep the root
        // Testing Library on the same copy so hooks share one dispatcher.
        "^react$": "<rootDir>/uis/backoffice/node_modules/react",
        "^react/jsx-runtime$":
          "<rootDir>/uis/backoffice/node_modules/react/jsx-runtime",
        "^react/jsx-dev-runtime$":
          "<rootDir>/uis/backoffice/node_modules/react/jsx-dev-runtime",
        "^react-dom$": "<rootDir>/uis/backoffice/node_modules/react-dom",
        "^react-dom/(.*)$":
          "<rootDir>/uis/backoffice/node_modules/react-dom/$1",
        // Streamdown's unified/marked stack is ESM-only; the UI tests use a
        // small component mock and assert the wrapper's hardened props.
        "^streamdown$": "<rootDir>/uis/backoffice/test/mocks/streamdown.tsx",
        "^use-stick-to-bottom$":
          "<rootDir>/uis/backoffice/test/mocks/use-stick-to-bottom.tsx",
      },
      clearMocks: true,
    },
  ],
};
