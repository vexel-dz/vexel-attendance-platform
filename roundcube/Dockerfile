FROM roundcube/roundcubemail:latest

# Trust the Vexel Soft local CA so STARTTLS to the internal mail server verifies.
COPY vexel-ca.crt /usr/local/share/ca-certificates/vexel-ca.crt
RUN update-ca-certificates
