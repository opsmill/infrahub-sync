import type {SidebarsConfig} from '@docusaurus/plugin-content-docs';

const sidebars: SidebarsConfig = {
  syncSidebar: [
    {
      type: 'category',
      label: 'Introduction',
      items: [
        'readme',
        'introduction/web-interface',
      ],
    },
    {
      type: 'category',
      label: 'Get started',
      items: [
        'get-started/demo',
        'get-started/install',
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
        'integrations/credentials',
      ],
    },
    {
      type: 'category',
      label: 'Mapping',
      items: [
        'mapping/write-a-configuration',
        'mapping/configuration-package',
      ],
    },
    {
      type: 'category',
      label: 'Plan and apply',
      items: [
        'plan-and-apply/running-a-sync',
      ],
    },
    {
      type: 'category',
      label: 'Automated syncs',
      items: [
        'automated-syncs/orchestration',
      ],
    },
    {
      type: 'category',
      label: 'Guides',
      items: [
        'guides/netbox-nautobot-side-by-side',
        'guides/migrate-from-netbox-nautobot',
      ],
    },
    {
      type: 'category',
      label: 'Deployment & management',
      items: [
        {
          type: 'category',
          label: 'Install & configure',
          items: [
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
            'deploy/observe/day-2-operations',
          ],
        },
        {
          type: 'category',
          label: 'Maintain & upgrade',
          items: [
            'deploy/maintain/v2-to-v3',
          ],
        },
        {
          type: 'category',
          label: 'Accounts & security',
          items: [
            'deploy/security/accounts',
          ],
        },
        'deploy/troubleshoot',
      ],
    },
    {
      type: 'category',
      label: 'Development resources',
      items: [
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
