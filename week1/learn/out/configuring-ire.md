# Configuring CMDB Identification and Reconciliation

Release version: Brazil

Updated September 10, 2026

![](https://www.servicenow.com/docs/portal-asset/ico-clock) 1 minute to read

Configure the necessary rules for CMDB Identification and Reconciliation (IRE) to function effectively.

## Configuration overview

- [Create identification rules](https://www.servicenow.com/docs/r/zf4CFrQ4oaR8UN3GV4kT5g/63F~KcB9VvjvfxP5vbmMXA) Identification rules are essential in correctly identifying CIs in the CMDB to prevent the creation of duplicate CIs. Effective identification rules help determine whether an incoming CI is added to the CMDB or used to update and existing CI.
- [Create reconciliation rules](https://www.servicenow.com/docs/r/zf4CFrQ4oaR8UN3GV4kT5g/BaNCGMv8mN9WS73VMCh2zg) Static and dynamic reconciliation rules determine which discovery source is authorized to update which CI attributes. Reconciliation rules are important in preventing discovery sources from overwriting each other's updates to the same attribute values.
- [Create data source rules](https://www.servicenow.com/docs/r/zf4CFrQ4oaR8UN3GV4kT5g/VwgNd9UMN3Mh~b5kqOzH9w)Data source rules prevent discovery sources from inserting new CIs for a specific class. Data source rules are useful in preventing untrusted discovery sources from creating new CIs while continuing to trust these discovery sources in updating existing CIs.
- [Create dependent relationship rules](https://www.servicenow.com/docs/r/zf4CFrQ4oaR8UN3GV4kT5g/83THo_T8H61d49jA5svhQA)Dependent relationship rules define the dependency structure of the CI types and the relationship types in service definitions, which help in CI identification and in the construction of business service maps.
