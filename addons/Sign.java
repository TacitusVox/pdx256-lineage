// SPDX-License-Identifier: GPL-2.0-only
import com.android.apksig.ApkSigner;
import com.android.apksig.ApkVerifier;

import java.io.File;
import java.io.FileInputStream;
import java.io.InputStream;
import java.security.KeyStore;
import java.security.MessageDigest;
import java.security.PrivateKey;
import java.security.cert.X509Certificate;
import java.util.List;

/** Sign.java STORE ALIAS IN OUT, with the store's password in STORE_PASSWORD. */
public class Sign {
    public static void main(String[] args) throws Exception {
        char[] password = System.getenv("STORE_PASSWORD").toCharArray();
        KeyStore store = KeyStore.getInstance("PKCS12");
        try (InputStream in = new FileInputStream(args[0])) {
            store.load(in, password);
        }
        PrivateKey key = (PrivateKey) store.getKey(args[1], password);
        X509Certificate certificate = (X509Certificate) store.getCertificate(args[1]);
        File signed = new File(args[3]);
        new ApkSigner.Builder(List.of(new ApkSigner.SignerConfig.Builder(
                "APP", key, List.of(certificate)).build()))
                .setInputApk(new File(args[2]))
                .setOutputApk(signed)
                .setV1SigningEnabled(false)
                .setV2SigningEnabled(true)
                .setV3SigningEnabled(true)
                .setV4SigningEnabled(false)
                .build().sign();
        // For the Android versions these packages are for, only v3 would be looked at. 24 is the
        // first version that knows v2.
        ApkVerifier.Result result = new ApkVerifier.Builder(signed)
                .setMinCheckedPlatformVersion(24).build().verify();
        if (!result.isVerified() || !result.isVerifiedUsingV2Scheme() || !result.isVerifiedUsingV3Scheme()) {
            throw new IllegalStateException("not verified: " + result.getErrors());
        }
        byte[] digest = MessageDigest.getInstance("SHA-256").digest(certificate.getEncoded());
        StringBuilder hex = new StringBuilder();
        for (byte b : digest) hex.append(String.format("%02x", b));
        System.out.println("signed with v2 and v3, certificate " + hex);
    }
}
