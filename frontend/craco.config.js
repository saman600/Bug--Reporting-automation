// craco.config.js
const path = require("path");
require("dotenv").config();

// Check if we're in development/preview mode (not production build)
// Craco sets NODE_ENV=development for start, NODE_ENV=production for build
const isDevServer = process.env.NODE_ENV !== "production";

// Environment variable overrides
const config = {
  enableHealthCheck: process.env.ENABLE_HEALTH_CHECK === "true",
};

// ---------------------------------------------------------------------------
// stripModuleScopePlugin
// ---------------------------------------------------------------------------
// CRA's `ModuleScopePlugin` forbids ANY import whose resolved path lives
// outside `src/`. That includes paths that `@pmmmwh/react-refresh-webpack-
// plugin` (nested inside react-scripts@5.0.1) injects via `ProvidePlugin`:
//
//     __react_refresh_utils__  →  <abs>/node_modules/@pmmmwh/…/RefreshUtils.js
//     RefreshUtils.js          →  require('react-refresh/runtime')
//
// When the runtime resolves to a version outside the plugin's peer range,
// the plugin emits the resolved path as-is and ModuleScopePlugin then fails
// with:
//
//   "You attempted to import <abs>/node_modules/react-refresh/runtime.js
//    which falls outside of the project src/ directory."
//
// The safe, targeted fix is to strip ONLY ModuleScopePlugin from the final
// webpack config. Every other resolve plugin (SRI, module-not-found
// messenger, TS path-mapping, etc.) is kept intact and React Fast Refresh
// stays fully enabled.
// ---------------------------------------------------------------------------
function stripModuleScopePlugin(webpackConfig) {
  if (webpackConfig && webpackConfig.resolve && Array.isArray(webpackConfig.resolve.plugins)) {
    webpackConfig.resolve.plugins = webpackConfig.resolve.plugins.filter(
      (plugin) =>
        !plugin ||
        !plugin.constructor ||
        plugin.constructor.name !== "ModuleScopePlugin"
    );
  }
  return webpackConfig;
}

function makeDevServerV5Compatible(devServerConfig) {
  const {
    https,
    onAfterSetupMiddleware,
    onBeforeSetupMiddleware,
    onListening,
    setupMiddlewares,
    ...compatibleConfig
  } = devServerConfig;

  compatibleConfig.server =
    typeof https === "object"
      ? { type: "https", options: https }
      : https
        ? "https"
        : "http";
  compatibleConfig.headers = {
    ...compatibleConfig.headers,
    "Cross-Origin-Resource-Policy": "same-origin",
  };

  if (onBeforeSetupMiddleware || setupMiddlewares) {
    compatibleConfig.setupMiddlewares = (middlewares, devServer) => {
      if (onBeforeSetupMiddleware) {
        onBeforeSetupMiddleware(devServer);
      }

      return setupMiddlewares
        ? setupMiddlewares(middlewares, devServer)
        : middlewares;
    };
  }

  compatibleConfig.onListening = (devServer) => {
    devServer.close ??= (callback) => devServer.stopCallback(callback);

    if (onListening) {
      onListening(devServer);
    }
    if (onAfterSetupMiddleware) {
      onAfterSetupMiddleware(devServer);
    }
  };

  return compatibleConfig;
}

// Conditionally load health check modules only if enabled
let WebpackHealthPlugin;
let setupHealthEndpoints;
let healthPluginInstance;

if (config.enableHealthCheck) {
  WebpackHealthPlugin = require("./plugins/health-check/webpack-health-plugin");
  setupHealthEndpoints = require("./plugins/health-check/health-endpoints");
  healthPluginInstance = new WebpackHealthPlugin();
}

let webpackConfig = {
  eslint: {
    configure: {
      extends: ["plugin:react-hooks/recommended"],
      rules: {
        "react-hooks/rules-of-hooks": "error",
        "react-hooks/exhaustive-deps": "warn",
      },
    },
  },
  webpack: {
    alias: {
      '@': path.resolve(__dirname, 'src'),
    },
    configure: (webpackConfig) => {

      // Add ignored patterns to reduce watched directories
        webpackConfig.watchOptions = {
          ...webpackConfig.watchOptions,
          ignored: [
            '**/node_modules/**',
            '**/.git/**',
            '**/build/**',
            '**/dist/**',
            '**/coverage/**',
            '**/public/**',
        ],
      };

      // Strip ModuleScopePlugin (see docblock above stripModuleScopePlugin).
      stripModuleScopePlugin(webpackConfig);

      // Add health check plugin to webpack if enabled
      if (config.enableHealthCheck && healthPluginInstance) {
        webpackConfig.plugins.push(healthPluginInstance);
      }
      return webpackConfig;
    },
  },
};

webpackConfig.devServer = (devServerConfig) => {
  // Add health check endpoints if enabled
  if (config.enableHealthCheck && setupHealthEndpoints && healthPluginInstance) {
    const originalSetupMiddlewares = devServerConfig.setupMiddlewares;

    devServerConfig.setupMiddlewares = (middlewares, devServer) => {
      // Call original setup if exists
      if (originalSetupMiddlewares) {
        middlewares = originalSetupMiddlewares(middlewares, devServer);
      }

      // Setup health endpoints
      setupHealthEndpoints(devServer, healthPluginInstance);

      return middlewares;
    };
  }

  return devServerConfig;
};

// Wrap with visual edits (automatically adds babel plugin, dev server, and
// overlay in dev mode). Visual-edits is compatible with CRACO + React 18 +
// react-scripts 5 as long as ModuleScopePlugin is stripped (see docblock
// above). We keep visual-edits enabled when installed and no-op when it is
// not.
if (isDevServer) {
  try {
    const { withVisualEdits } = require("@emergentbase/visual-edits/craco");
    webpackConfig = withVisualEdits(webpackConfig);
  } catch (err) {
    if (err.code === 'MODULE_NOT_FOUND' && err.message.includes('@emergentbase/visual-edits/craco')) {
      console.warn(
        "[visual-edits] @emergentbase/visual-edits not installed — visual editing disabled."
      );
    } else {
      throw err;
    }
  }
}

// -----------------------------------------------------------------------
// Belt-and-braces: run our own `configure` LAST so that even if
// `withVisualEdits` (or any future wrapper) chained its own configure ahead
// of ours, ModuleScopePlugin is guaranteed to be removed by the time
// webpack starts. Composes existing configure fn (if any) instead of
// replacing it.
// -----------------------------------------------------------------------
const previousConfigure = webpackConfig.webpack && webpackConfig.webpack.configure;
webpackConfig.webpack = {
  ...(webpackConfig.webpack || {}),
  configure: (cfg, context) => {
    const next = typeof previousConfigure === "function"
      ? previousConfigure(cfg, context) || cfg
      : cfg;
    return stripModuleScopePlugin(next);
  },
};

const configureDevServer = webpackConfig.devServer;
webpackConfig.devServer = (devServerConfig) =>
  makeDevServerV5Compatible(configureDevServer(devServerConfig));

module.exports = webpackConfig;
