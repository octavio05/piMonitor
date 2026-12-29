// Prueba piMonitor y lo despliega en la Raspberry Pi. Se lanza a mano.
pipeline {
    agent any

    options {
        disableConcurrentBuilds()
        timeout(time: 15, unit: 'MINUTES')
    }

    stages {
        stage('Pruebas') {
            steps {
                sh 'python3 -m unittest'
            }
        }

        stage('Desplegar') {
            steps {
                withCredentials([
                    sshUserPrivateKey(credentialsId: 'pimonitor-ssh',
                                      keyFileVariable: 'PI_CLAVE', usernameVariable: 'PI_USUARIO'),
                    string(credentialsId: 'pimonitor-host', variable: 'PI_HOST'),
                    file(credentialsId: 'pimonitor-configuracion', variable: 'PI_CONFIGURACION')
                ]) {
                    // Comillas simples: los secretos los lee el shell, no Groovy.
                    sh '''
                        set +x -eu
                        version="$BUILD_NUMBER-$(git rev-parse --short HEAD)"
                        destino="piMonitor/versiones/$version"
                        mkdir -p -m 700 "$JENKINS_HOME/.ssh"

                        en_la_pi() {
                            ssh -i "$PI_CLAVE" \
                                -o BatchMode=yes \
                                -o IdentitiesOnly=yes \
                                -o ConnectTimeout=15 \
                                -o ServerAliveInterval=15 \
                                -o StrictHostKeyChecking=accept-new \
                                -o UserKnownHostsFile="$JENKINS_HOME/.ssh/known_hosts" \
                                "$PI_USUARIO@$PI_HOST" "$1"
                        }

                        # Archivo intermedio: con una tubería, sh no vería un fallo de git archive.
                        paquete=$(mktemp)
                        trap 'rm -f "$paquete"' EXIT
                        trap 'exit 1' HUP INT TERM  # al cancelar, sh no pasaría por EXIT
                        git archive --format=tar -o "$paquete" HEAD

                        echo "Enviando la versión $version"
                        en_la_pi "mkdir -p piMonitor/versiones && mkdir $destino" < /dev/null
                        en_la_pi "tar -x -C $destino" < "$paquete"
                        en_la_pi "umask 077 && cat > $destino/configuracion.toml" < "$PI_CONFIGURACION"
                        en_la_pi "sh $destino/despliegue/activar.sh" < /dev/null
                    '''
                }
            }
        }
    }
}
