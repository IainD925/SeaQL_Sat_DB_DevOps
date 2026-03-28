# Setup Guide

Deploying this projet is straightforward -  6 steps with instructions to creating and configuring resources and permissions to run this demo.

You need an Azure subscription with an Azure SQL Server and a dummy Database reachable from Azure DevOps.

Azure offer Azure SQL Server with 10 free databases - I strongly recommend using that offer when testing!

It should go without saving but you deploy at your own risk.  No warrenty, safety, supoprt or assurance is provided!

---

## Step 1. Azure resources

1. In the Azure Portal, create a **Azure SQL Server**.
2. Create a database on that server (e.g. `db-data-contract-demo`).
3. Under the SQL Server's **Networking** settings, ensure **Allow Azure services and resources to access this server** is enabled so hosted build agents can connect.

Record the fully qualified server name (e.g. `your-server.database.windows.net`) and database name — these become the `SQL-HOST` and `DB-NAME` values used by the pipeline.

---

## 2. Microsoft Entra ID (AAD) Admin on the SQL Server

The pipeline uses Entra ID token authentication, so the SQL Server must have an Entra ID admin assigned.

1. In the Azure Portal, navigate to your **SQL Server** resource.
2. Go to **Settings → Microsoft Entra ID** (formerly Azure Active Directory).
3. Click **Set admin** and choose an Entra ID user or group you control.
4. Save.

You will use this admin account in step 5 to create the contained database user for the pipeline's service principal.

---

## 3. Azure DevOps Service Connection

The release pipeline expects an Azure Resource Manager service connection named `sc-azure-data-contracts-demo`.

1. In your Azure DevOps project, go to **Project Settings → Service connections**.
2. Click **New service connection → Azure Resource Manager → Service principal (automatic)** (or manual if you have an existing App Registration).
3. Select the subscription and resource group containing your SQL Server.
4. Name the connection **`sc-azure-data-contracts-demo`** (or whatever you prefer - just remember to update `azureServiceConnection` in `azure-pipelines.yml` to align).
5. Save.

Note the **display name of the App Registration / Service Principal**. Alternativly click **Manage App registration** on the service connection 'Details' area — this will open the Azure Entra ID App Registration page.  This is what you will use in the SQL `CREATE USER` statement below.

---

## 4. Key Vault for Direct YAML Secret Retrieval

The pipeline uses `AzureKeyVault@2` directly in YAML and retrieves secrets at job runtime.

1. In the Azure Portal, create a Key Vault (e.g. `kv-db-devops-harness-uks`).
2. Add two secrets:

   | Secret Name | Value |
   |---|---|
   | `SQL-HOST` | `your-server.database.windows.net` |
   | `DB-NAME`  | `your-database-name` |

3. Under **Access control (IAM)** grant the Azure DevOps service principal the role 'Key Vault Secrets User'.

`azure-pipelines.yml` contains:

```yaml
variables:
- name: azureServiceConnection
  value: sc-azure-data-contracts-demo
- name: keyVaultName
  value: kv-db-devops-harness-uks
...
stages:
...
    - task: AzureKeyVault@2
      displayName: Load SQL connection secrets from Key Vault
      inputs:
        azureSubscription: '$(azureServiceConnection)'
        KeyVaultName: '$(keyVaultName)'
        SecretsFilter: 'SQL-HOST,DB-NAME'
        RunAsPreJob: true
```
`RunAsPreJob: true` which ensures secrets are available to all subsequent tasks in the job.

### Optional multi-environment vault naming

For Dev/Test/Prod, use separate vaults and set `keyVaultName` per stage (for example, `kv-db-devops-harness-dev`, `kv-db-devops-harness-test`, `kv-db-devops-harness-prod`).

---

## 5. Create the Service Principal as a Contained Database User

This is a critical step to enable token authentication. The service principal behind `sc-azure-data-contracts-demo` must exist as a user in the target database.

### Connect as the Entra ID admin

Using SSMS, Azure Data Studio, or the Azure Portal Query Editor, connect to the **target database** (not `master`) as the Entra ID admin configured in step 2.

```sql
CREATE USER [<service-principal-display-name>] FROM EXTERNAL PROVIDER;
```
Replace `<service-principal-display-name>` with the exact display name of the service principal from step 3 (e.g., `sc-azure-data-contracts-demo` or whatever the App Registration is named in Entra ID).

> **Important:** Run this while connected to the **specific database**, not `master`. This creates a contained database user scoped to that database.

### Grant permissions

The pipeline runs DDL (`DROP TABLE`, `CREATE TABLE`, `sp_rename`) and DML (`INSERT`, `SELECT`), for demo purposes the simplest option is:

```sql
ALTER ROLE db_owner ADD MEMBER [<service-principal-display-name>];
```

However for least-privilege use:

```sql
ALTER ROLE db_ddladmin   ADD MEMBER [<service-principal-display-name>];
ALTER ROLE db_datawriter ADD MEMBER [<service-principal-display-name>];
ALTER ROLE db_datareader ADD MEMBER [<service-principal-display-name>];
```

### Verify

```sql
SELECT 
    USER_NAME(member_principal_id) AS MemberName,
    USER_NAME(role_principal_id) AS Role,
    dp.type_desc AS UserType
FROM sys.database_role_members drm
INNER JOIN sys.database_principals dp
    ON drm.member_principal_id = dp.principal_id
INNER JOIN sys.database_principals rp
    ON drm.role_principal_id = rp.principal_id
ORDER BY USER_NAME(member_principal_id) ASC;
```

---

## 6. Pipeline Setup

1. In Azure DevOps, go to **Pipelines → New pipeline**.
2. Point it at this repository and select `azure-pipelines.yml`.
3. On the first run, Azure DevOps will prompt you to authorize the service connection — approve it.
4. Run with the `demoScenario` parameter set to `baseline` for the first test.

--- Information, Troubleshooting Cnd clean-up

## 7. How Token Authentication Works at Runtime

Understanding the flow helps with troubleshooting:

1. The `AzureCLI@2` task runs `az account get-access-token --resource https://database.windows.net` using the service connection's identity.
2. Azure returns a short-lived OAuth access token scoped to Azure SQL.
3. The token is stored as a secret pipeline variable (`AZURE_SQL_ACCESS_TOKEN`).
4. **SQL scripts** — `Invoke-Sqlcmd -AccessToken $token` passes the token directly to the SqlServer PowerShell module.
5. **Soda** — `quality/soda/configuration.yml` reads the token from the `AZURE_SQL_ACCESS_TOKEN` environment variable via `${AZURE_SQL_ACCESS_TOKEN}`.
6. **Great Expectations** — `quality/ge/ge_validate_orders.py` encodes the token into the ODBC `attrs_before` connection attribute expected by `pyodbc` / `SQLAlchemy`.

Azure SQL validates the token's `oid` / `appid` claim against the contained database user created in step 5. If the user does not exist — or the display name does not match — the connection is rejected with a login failure.

---

## 8. Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `Login failed for user '<token-identified principal>'` | Contained database user missing or name mismatch | Re-run `CREATE USER` with the exact service principal display name |
| `Failed to acquire Azure SQL access token` | Service connection misconfigured or lacks permissions | Verify the service connection in Azure DevOps and that the SP has at least **Reader** on the subscription |
| `Cannot open server … requested by the login` | Database name incorrect or server firewall blocking | Check `DB-NAME` secret value; ensure Azure services are allowed through the server firewall |
| Soda scan exits with connection error | `AZURE_SQL_ACCESS_TOKEN` env var not passed or expired | Confirm the env mapping in the pipeline YAML; tokens expire after ~1 hour |
| `ODBC Driver 18 for SQL Server` not found | Driver missing on build agent | The `windows-latest` hosted image includes this driver by default; if using a self-hosted agent, install the driver |
| `pip install` fails for `pyodbc` | Missing C build tools on Linux agents | This pipeline uses `windows-latest`; if switching to Linux, install `unixodbc-dev` first |
| `AzureKeyVault@2` cannot read secrets | Service connection identity is missing `get`/`list` on vault secrets | Grant Key Vault Secrets `Get` and `List` to the service principal used by `sc-azure-data-contracts-demo` |

---

## 9. Cleaning Up

To tear down the demo resources:

1. Delete the Azure SQL Database and logical server (or just the database if the server is shared).
2. Remove the Key Vault secrets or delete the Key Vault.
3. Delete the service connection in Azure DevOps.
4. Remove pipeline access from the Key Vault or delete the Key Vault.
5. Delete the pipeline definition if no longer needed.