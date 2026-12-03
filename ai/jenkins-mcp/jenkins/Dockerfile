# Using jenkins/jenkins:lts (JDK 21) instead of the legacy lts-jdk17 tag because
# jwt-auth-filter, mcp-server, and current configuration-as-code transitive plugins
# require Jenkins core >= 2.568.3.
FROM jenkins/jenkins:lts

ENV JAVA_OPTS="-Djenkins.install.runSetupWizard=false -Dio.jenkins.plugins.mcp.server.Endpoint.requireOriginMatch=false"
ENV CASC_JENKINS_CONFIG="/var/jenkins_home/casc.yaml"

COPY plugins.txt /usr/share/jenkins/ref/plugins.txt
RUN jenkins-plugin-cli --plugin-file /usr/share/jenkins/ref/plugins.txt

COPY casc.yaml /usr/share/jenkins/ref/casc.yaml
COPY init.groovy.d/ /usr/share/jenkins/ref/init.groovy.d/
