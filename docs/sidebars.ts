import type {SidebarsConfig} from '@docusaurus/plugin-content-docs';

const sidebars: SidebarsConfig = {
  syncSidebar: [
    {
      type: 'category',
      label: 'Introduction',
      items: [
        'readme',
        'introduction/how-it-works',
        'introduction/architecture',
        'introduction/interfaces',
        'introduction/web-interface',
      ],
    },
    {
      type: 'category',
      label: 'Get started',
      items: [
        'get-started/demo',
        'get-started/install',
        'get-started/first-sync',
        'get-started/quickstart-compose',
        'get-started/netbox-to-existing-infrahub',
        'get-started/nautobot-to-existing-infrahub',
      ],
    },
    {
      type: 'category',
      label: 'Tutorials',
      items: [
        'tutorials/netbox-demo-to-infrahub',
      ],
    },
    {
      type: 'category',
      label: 'Integrations',
      items: [
        'integrations/overview',
        'integrations/managing-adapters',
        'integrations/git-runtime',
        'integrations/authoring-adapters',
        'integrations/aci',
        'integrations/device42',
        'integrations/genericrestapi',
        'integrations/infrahub',
        'integrations/ipfabric',
        'integrations/librenms',
        'integrations/local-adapters',
        'integrations/msgraph',
        'integrations/nautobot',
        'integrations/netbox',
        'integrations/observium',
        'integrations/peering-manager',
        'integrations/peeringdb',
        'integrations/prometheus',
        'integrations/slurpit',
        'integrations/webex',
        'integrations/rest-api-examples',
        'integrations/credentials',
      ],
    },
    {
      type: 'category',
      label: 'Mapping',
      link: {type: 'doc', id: 'mapping/overview'},
      items: [
        'mapping/prepare-the-schema',
        'mapping/write-a-configuration',
        'mapping/map-data',
        'mapping/register-and-validate',
        'mapping/update',
        'mapping/configuration-package',
      ],
    },
    {
      type: 'category',
      label: 'Plan and apply',
      link: {type: 'doc', id: 'plan-and-apply/overview'},
      items: [
        'plan-and-apply/create-review-apply',
        'plan-and-apply/sync-without-review',
        'plan-and-apply/proposed-change',
        'plan-and-apply/running-a-sync',
      ],
    },
    {
      type: 'category',
      label: 'Automated syncs',
      link: {type: 'doc', id: 'automated-syncs/overview'},
      items: [
        'automated-syncs/schedule',
        'automated-syncs/manage-schedules',
        'automated-syncs/external-schedulers',
        'automated-syncs/orchestration',
      ],
    },
    {
      type: 'category',
      label: 'Sync history and recovery',
      link: {type: 'doc', id: 'history-and-recovery/overview'},
      items: [
        'history-and-recovery/history',
        'history-and-recovery/recover',
      ],
    },
    {
      type: 'category',
      label: 'Guides',
      link: {type: 'doc', id: 'guides/overview'},
      items: [
        'guides/keep-in-sync',
        'guides/netbox-nautobot-side-by-side',
        'guides/migrate-from-netbox-nautobot',
        'guides/map-netbox-nautobot-data',
        'guides/netbox-feature-equivalents',
        'guides/inventory-from-discovery',
        'guides/rest-api-without-adapter',
        'guides/best-practices',
      ],
    },
    {
      type: 'category',
      label: 'Deployment & management',
      items: [
        {
          type: 'category',
          label: 'Install & configure',
          link: {type: 'doc', id: 'deploy/install/overview'},
          items: [
            'deploy/install/configure',
            'deploy/install/compose-deployment',
            'deploy/install/kubernetes',
            'deploy/install/container-image',
            'deploy/install/private-ca',
            'deploy/install/platforms-and-limits',
          ],
        },
        {
          type: 'category',
          label: 'Run & observe',
          items: [
            'deploy/observe/health',
            'deploy/observe/logs',
            'deploy/observe/day-2-operations',
          ],
        },
        {
          type: 'category',
          label: 'Maintain & upgrade',
          items: [
            'deploy/maintain/upgrade',
            'deploy/maintain/v2-to-v3',
          ],
        },
        {
          type: 'category',
          label: 'Accounts & security',
          items: [
            'deploy/security/accounts',
            'deploy/security/api-tokens',
            'deploy/security/secrets',
          ],
        },
        'deploy/troubleshoot',
      ],
    },
    {
      type: 'category',
      label: 'Development resources',
      items: [
        'automate/python-client',
        'automate/http-api',
        'automate/ai-agent',
      ],
    },
    {
      type: 'category',
      label: 'Reference',
      items: [
        'reference/config',
        'reference/schema-mapping',
        'reference/python-api',
        'reference/cli',
        'reference/incremental-extraction',
        'reference/durable-product-records',
        'reference/cache-layout',
        'reference/sync-http-api',
        'reference/service-settings',
        'reference/validation-messages',
        'reference/glossary',
      ],
    },
    {
      type: 'category',
      label: 'Release notes',
      collapsible: true,
      collapsed: true,
      link: {
        type: 'generated-index',
        slug: 'release-notes',
      },
      items: [
        {
          type: 'category',
          label: 'Infrahub Sync',
          link: {
            type: 'generated-index',
            slug: 'release-notes/infrahub-sync',
          },
          items: [
            'release-notes/infrahub-sync/release-2_1_0',
            'release-notes/infrahub-sync/release-2_0_1',
            'release-notes/infrahub-sync/release-2_0_0',
            'release-notes/infrahub-sync/release-1_6_0',
            'release-notes/infrahub-sync/release-1_5_6',
          ],
        },
      ],
    },
    {
      type: 'category',
      label: 'Contribute',
      items: [
        'contributing',
        'development-stack',
      ],
    },
  ]
};

export default sidebars;
