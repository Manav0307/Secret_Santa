# Rotating the laptop's AWS access key

The deploy profile `Manav_dev_` uses an IAM user access key stored only in `~/.aws/credentials`
on the laptop. CI has no AWS credentials. Rotate the key every 90 days, and **immediately** if it
may have leaked (committed, pasted, laptop lost).

## Routine rotation (no downtime)

An IAM user can have two keys, so create the new one first.

```powershell
$user = aws iam get-user --profile Manav_dev_ --query User.UserName --output text
aws iam list-access-keys --user-name $user --profile Manav_dev_ --query "AccessKeyMetadata[].{id:AccessKeyId,status:Status,created:CreateDate}"
aws iam create-access-key --user-name $user --profile Manav_dev_
```

1. Write the new key ID and secret into `~/.aws/credentials` under `[Manav_dev_]` with a text editor
   (don't put the secret in the shell history or any file in the repo).
2. Check it works: `aws sts get-caller-identity --profile Manav_dev_`
3. Deactivate the old key and wait a day, then delete it:
   ```powershell
   aws iam update-access-key --user-name $user --access-key-id <OLD_ID> --status Inactive --profile Manav_dev_
   aws iam delete-access-key --user-name $user --access-key-id <OLD_ID> --profile Manav_dev_
   ```

## Leaked key

1. **Deactivate it now** (IAM console → Users → Security credentials, or the command above). This
   comes before anything else.
2. Create a new key as above.
3. CloudTrail → Event history, filter by the old access key ID: look for calls you didn't make
   (new users or keys, EC2 instances, changes to billing).
4. If the key was committed: deactivating it is what matters. Rewriting git history doesn't
   help once it was pushed.
5. Check the budget alerts and Cost Explorer for the next few days.

## Never

- Use the root user's keys (it should have none).
- Put keys in `samconfig.toml`, `.env`, the repo, or GitHub secrets.
