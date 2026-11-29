# Get started with CMDB Data Manager

Release version: Brazil

Updated September 10, 2026

![](https://www.servicenow.com/docs/portal-asset/ico-clock) 1 minute to read

The Data Manager overview page in CMDB Workspace provides a dashboard view of Data Manager tasks, and lets you get started in using the CMDB Data Manager.

## Before you begin

Role required: sn_cmdb_admin

## Procedure

1. Navigate to Workspaces > CMDB Workspace > Governance.
2. Select Data Manager overview in the navigation bar. The Data Manager overview page provides the following cards:
    - **Open tasks**: Count of the open tasks created for Data Manager policies. Drill down the card to open a list view with details of the tasks associated with the card.
    - **Unassigned tasks**: Count of the open tasks created for Data Manager policies, which aren't assigned. Drill down the card to open a list view with details of the tasks associated with the card.
    - **Pending tasks**: Tasks in Pending state, such as archive tasks where archive is still being processed.
    - **Closed incomplete tasks**: Tasks that encountered errors while processing, resulting with the task not completing successfully. Such tasks are in a Closed Incomplete state.
    - **Overdue tasks**: Count of tasks with a due date, such as attestation tasks, whose due date has passed.
    - **Aging tasks**: A bar chart showing counts of tasks without a due date and with no activity for over the number of days specified by the sn_cmdb_ws.glide.cmdb.data.manager.aging.policy.task.timeframe system property (30 by default).
    - **Policies failing evaluation**: Policies whose evaluation failed at some point and are in an error state. These policies require your attention, and after resolving any issues, you can publish them again.
    - **Workload**
        - Groups: Tasks that are assigned to a group.
        - Individuals: Tasks that are assigned to individual users.

## What to do next

- [Create a CMDB Data Manager policy](https://www.servicenow.com/docs/r/zf4CFrQ4oaR8UN3GV4kT5g/Vh0a7mlqb5tcuH~QZasq9Q).
- [Manage retirement definitions for CMDB Data Manager](https://www.servicenow.com/docs/r/zf4CFrQ4oaR8UN3GV4kT5g/Yg8H93P8Y1xKmRnL~hX7gQ?section=data-manager-manage-ret-def-wrkspc).
- [Manage exclusion lists for CMDB Data Manager](https://www.servicenow.com/docs/r/zf4CFrQ4oaR8UN3GV4kT5g/C95qIz4Od1kldZA0s6Stgg).
- [View CMDB Data Manager analytics](https://www.servicenow.com/docs/r/zf4CFrQ4oaR8UN3GV4kT5g/BHE8Yw17Em~_zYkT7WYseA).
- View properties and other settings for CMDB Data Manager by selecting Settings in the left navigation pane. For details about the system properties associated with those settings, see [Components related to CMDB Data Manager](https://www.servicenow.com/docs/r/zf4CFrQ4oaR8UN3GV4kT5g/WfjkQxAOiSnivqzEp0oS8Q).
