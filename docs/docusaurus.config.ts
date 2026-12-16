import {themes as prismThemes} from 'prism-react-renderer';
import type {Config} from '@docusaurus/types';
import type * as Preset from '@docusaurus/preset-classic';

const config: Config = {
  title: 'Infrahub Sync`',
  tagline: 'a versatile Python package that synchronizes data between a source and a destination system',
  favicon: 'img/favicon.ico',

  // Set the production url of your site here
  url: 'https://your-docusaurus-site.example.com',
  // Set the /<baseUrl>/ pathname under which your site is served
  // For GitHub pages deployment, it is often '/<projectName>/'
  baseUrl: '/',

  organizationName: 'opsmill',
  projectName: 'infrahub-sync',

  onBrokenLinks: 'throw',
  onBrokenMarkdownLinks: 'warn',
  onDuplicateRoutes: "throw",
  // Even if you don't use internationalization, you can use this field to set
  // useful metadata like html lang. For example, if your site is Chinese, you
  // may want to replace "en" with "zh-Hans".
  i18n: {
    defaultLocale: 'en',
    locales: ['en'],
  },

  plugins: [
    [
      '@docusaurus/plugin-client-redirects',
      {
        redirects: [
          {
            from: '/guides/installation',
            to: '/deploy/install/install',
          },
          {
            from: '/guides/creation',
            to: '/mapping/write-a-configuration',
          },
          {
            from: '/guides/run',
            to: '/plan-and-apply/create-review-apply',
          },
          {
            from: '/guides/custom-certificates',
            to: '/deploy/install/private-ca',
          },
          {
            from: '/development',
            to: '/contributing',
          },
          {
            from: '/guides/web-interface',
            to: '/introduction/web-interface',
          },
          {
            from: '/tutorials/try-the-netbox-demo',
            to: '/get-started/demo',
          },
          {
            from: '/installation',
            to: '/deploy/install/install',
          },
          {
            from: '/tutorials/nautobot-to-existing-infrahub',
            to: '/get-started/first-sync',
          },
          {
            from: '/tutorials/netbox-to-existing-infrahub',
            to: '/get-started/first-sync',
          },
          {
            from: '/quickstart-compose',
            to: '/deploy/install/install',
          },
          {
            from: '/adapters/aci',
            to: '/integrations/aci',
          },
          {
            from: '/adapters/authoring-adapters',
            to: '/automate/build-an-adapter',
          },
          {
            from: '/guides/credentials',
            to: '/integrations/credentials',
          },
          {
            from: '/adapters/device42',
            to: '/integrations/rest-api-examples',
          },
          {
            from: '/adapters/genericrestapi',
            to: '/integrations/genericrestapi',
          },
          {
            from: '/adapters/git-runtime',
            to: '/deploy/install/adapters',
          },
          {
            from: '/adapters/infrahub',
            to: '/integrations/infrahub',
          },
          {
            from: '/adapters/ipfabric',
            to: '/integrations/ipfabric',
          },
          {
            from: '/adapters/librenms',
            to: '/integrations/rest-api-examples',
          },
          {
            from: '/adapters/local-adapters',
            to: '/automate/build-an-adapter',
          },
          {
            from: '/adapters/managing-adapters',
            to: '/deploy/install/adapters',
          },
          {
            from: '/adapters/msgraphsync',
            to: '/integrations/msgraph',
          },
          {
            from: '/adapters/nautobot',
            to: '/integrations/nautobot',
          },
          {
            from: '/adapters/netbox',
            to: '/integrations/netbox',
          },
          {
            from: '/adapters/observium',
            to: '/integrations/rest-api-examples',
          },
          {
            from: '/adapters/choosing-an-adapter',
            to: '/integrations/overview',
          },
          {
            from: '/adapters/peering-manager',
            to: '/integrations/peering-manager',
          },
          {
            from: '/adapters/peeringdb',
            to: '/integrations/rest-api-examples',
          },
          {
            from: '/adapters/prometheus',
            to: '/integrations/prometheus',
          },
          {
            from: '/adapters/slurpit',
            to: '/integrations/slurpit',
          },
          {
            from: '/adapters/webex',
            to: '/integrations/webex',
          },
          {
            from: '/configuration-package',
            to: '/mapping/register-and-validate',
          },
          {
            from: '/creating-a-sync-project',
            to: '/mapping/write-a-configuration',
          },
          {
            from: '/running-a-sync',
            to: '/plan-and-apply/create-review-apply',
          },
          {
            from: '/orchestration',
            to: '/automated-syncs/overview',
          },
          {
            from: '/migrating-from-netbox-or-nautobot',
            to: '/guides/migrate-from-netbox-nautobot',
          },
          {
            from: '/using-netbox-or-nautobot-with-infrahub',
            to: '/guides/netbox-nautobot-side-by-side',
          },
          {
            from: '/compose-deployment',
            to: '/deploy/install/overview',
          },
          {
            from: '/container-image',
            to: '/deploy/install/container-image',
          },
          {
            from: '/kubernetes-deployment',
            to: '/deploy/install/overview',
          },
          {
            from: '/operations/supported-platforms-and-limits',
            to: '/deploy/install/platforms-and-limits',
          },
          {
            from: '/custom-certificates',
            to: '/deploy/install/private-ca',
          },
          {
            from: '/v2-to-v3',
            to: '/deploy/maintain/v2-to-v3',
          },
          {
            from: '/operations/day-2-operations',
            to: '/deploy/observe/health',
          },
          {
            from: '/guides/accounts',
            to: '/deploy/security/accounts',
          },
          {
            from: '/operations/compose-troubleshooting',
            to: '/deploy/troubleshoot',
          },
          {
            from: '/plan-and-apply/running-a-sync',
            to: '/plan-and-apply/create-review-apply',
          },
          {
            from: '/mapping/configuration-package',
            to: '/mapping/register-and-validate',
          },
          {
            from: '/automated-syncs/orchestration',
            to: '/automated-syncs/overview',
          },
          {
            from: '/deploy/observe/day-2-operations',
            to: '/deploy/observe/health',
          },
          {
            from: '/get-started/netbox-to-existing-infrahub',
            to: '/get-started/first-sync',
          },
          {
            from: '/get-started/nautobot-to-existing-infrahub',
            to: '/get-started/first-sync',
          },
          {
            from: '/integrations/peeringdb',
            to: '/integrations/rest-api-examples',
          },
          {
            from: '/integrations/librenms',
            to: '/integrations/rest-api-examples',
          },
          {
            from: '/integrations/observium',
            to: '/integrations/rest-api-examples',
          },
          {
            from: '/integrations/device42',
            to: '/integrations/rest-api-examples',
          },
          {
            from: '/integrations/managing-adapters',
            to: '/deploy/install/adapters',
          },
          {
            from: '/integrations/git-runtime',
            to: '/deploy/install/adapters',
          },
          {
            from: '/integrations/local-adapters',
            to: '/automate/build-an-adapter',
          },
          {
            from: '/integrations/authoring-adapters',
            to: '/automate/build-an-adapter',
          },
          {
            from: '/deploy/install/compose-deployment',
            to: '/deploy/install/overview',
          },
          {
            from: '/deploy/install/kubernetes',
            to: '/deploy/install/overview',
          },
          {
            from: '/get-started/quickstart-compose',
            to: '/deploy/install/install',
          },
          {
            from: '/get-started/install',
            to: '/deploy/install/install',
          },
          {
            from: '/use-with-an-ai-agent',
            to: '/automate/ai-agent',
          },
        ],
      },
    ],
  ],

  presets: [
    [
      "classic",
      {
        docs: {
          // Function form: the frozen 2.x pages have no editable source on `main`,
          // so they get no edit link. V3 keeps the previous target unchanged.
          editUrl: ({ version, versionDocsDirPath, docPath }) =>
            version === "2.x"
              ? undefined
              : `https://github.com/opsmill/infrahub-sync/tree/main/docs/${versionDocsDirPath}/${docPath}`,
          routeBasePath: "/",
          sidebarCollapsed: true,
          sidebarPath: "./sidebars.ts",
          lastVersion: "current",
          versions: {
            current: {
              label: "V3",
            },
            "2.x": {
              label: "V2",
              path: "v2",
              // Explicit: this snapshot carries no support or maintenance promise.
              banner: "none",
            },
          },
        },
        blog: false,
        theme: {
          customCss: "./src/css/custom.css",
        },
      } satisfies Preset.Options,
    ],
  ],

  themeConfig: {
    navbar: {
      logo: {
        alt: "Infrahub",
        src: "img/infrahub-hori.svg",
        srcDark: "img/infrahub-hori-dark.svg",
      },
      items: [
        {
          type: "docSidebar",
          sidebarId: "syncSidebar",
          position: "left",
          label: "Infrahub Sync",
        },
        {
          type: "docsVersionDropdown",
          position: "right",
        },
        {
          href: "https://github.com/opsmill/infrahub-sync",
          position: "right",
          className: "header-github-link",
          "aria-label": "GitHub repository",
        },
      ],
    },
    footer: {
      copyright: `Copyright © ${new Date().getFullYear()} - <b>Infrahub</b> by OpsMill.`,
    },
    prism: {
      theme: prismThemes.oneDark,
      additionalLanguages: ["bash", "python", "markup-templating", "django", "json", "toml", "yaml"],
    },
  } satisfies Preset.ThemeConfig,
};

export default config;
