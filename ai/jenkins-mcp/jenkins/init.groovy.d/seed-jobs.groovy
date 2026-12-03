import hudson.model.FreeStyleProject
import hudson.model.Item
import hudson.security.AuthorizationMatrixProperty
import hudson.security.Permission
import hudson.tasks.Shell
import jenkins.model.Jenkins
import org.jenkinsci.plugins.matrixauth.PermissionEntry
import org.jenkinsci.plugins.matrixauth.inheritance.InheritGlobalStrategy

def jenkins = Jenkins.get()

def addPermission = { Map<Permission, Set<PermissionEntry>> perms, Permission perm, PermissionEntry entry ->
    perms.computeIfAbsent(perm) { new LinkedHashSet<PermissionEntry>() }.add(entry)
}

def seedJob = { String name, String description, String script, Closure configurePerms ->
    if (jenkins.getItem(name) != null) {
        println("[seed-jobs] Job '${name}' already exists; keeping current configuration.")
        return
    }

    FreeStyleProject job = jenkins.createProject(FreeStyleProject, name)
    job.setDescription(description)
    job.buildersList.add(new Shell(script))

    Map<Permission, Set<PermissionEntry>> perms = new LinkedHashMap<>()
    configurePerms(perms)

    job.addProperty(new AuthorizationMatrixProperty(perms, new InheritGlobalStrategy()))
    job.save()
    job.scheduleBuild2(0)
    println("[seed-jobs] Job '${name}' created and initial build scheduled.")
}

seedJob(
    "payments-api",
    "Payments team pipeline/job. Alice (team-payments) can read and run builds; Bob (team-catalog) has read-only access.",
    "echo 'Build payments-api succeeded at '\$(date -u '+%Y-%m-%dT%H:%M:%SZ')"
) { Map<Permission, Set<PermissionEntry>> perms ->
    [Item.READ, Item.BUILD, Item.CANCEL, Item.WORKSPACE].each { perm ->
        addPermission(perms, perm, PermissionEntry.group("team-payments"))
        addPermission(perms, perm, PermissionEntry.user("alice.dev@example.com"))
    }
    addPermission(perms, Item.READ, PermissionEntry.group("team-catalog"))
    addPermission(perms, Item.READ, PermissionEntry.user("bob.dev@example.com"))
}

seedJob(
    "catalog-web",
    "Catalog team pipeline/job. Bob (team-catalog) can read and run builds; Alice (team-payments) has no access.",
    "echo 'Build catalog-web succeeded at '\$(date -u '+%Y-%m-%dT%H:%M:%SZ')"
) { Map<Permission, Set<PermissionEntry>> perms ->
    [Item.READ, Item.BUILD, Item.CANCEL, Item.WORKSPACE].each { perm ->
        addPermission(perms, perm, PermissionEntry.group("team-catalog"))
        addPermission(perms, perm, PermissionEntry.user("bob.dev@example.com"))
    }
}

seedJob(
    "infra-deploy-prod",
    "Restricted production deploy job. Only jenkins-admin (dev.user@example.com) has access.",
    "echo 'Prod deploy validated by admin at '\$(date -u '+%Y-%m-%dT%H:%M:%SZ')"
) { Map<Permission, Set<PermissionEntry>> perms ->
    [Item.READ, Item.BUILD, Item.CANCEL, Item.CONFIGURE, Item.WORKSPACE].each { perm ->
        addPermission(perms, perm, PermissionEntry.group("jenkins-admin"))
        addPermission(perms, perm, PermissionEntry.user("dev.user@example.com"))
    }
}
