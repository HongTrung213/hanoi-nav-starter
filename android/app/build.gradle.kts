plugins {
    id("com.android.application")
}

android {
    namespace = "com.hanoiselfnav.app"
    compileSdk = 36

    defaultConfig {
        applicationId = "com.hanoiselfnav.app"
        minSdk = 26
        targetSdk = 36
        versionCode = 12
        versionName = "0.12.0"
        // Override with: gradlew assembleDebug -PbackendUrl=https://map.example.vn
        val backendUrl = providers.gradleProperty("backendUrl").getOrElse("http://10.0.2.2:8088")
        buildConfigField("String", "BACKEND_URL", "\"$backendUrl\"")
        manifestPlaceholders["cleartext"] = "false"
    }

    buildTypes {
        debug {
            // Plain HTTP is only for testing against a PC on the same Wi-Fi.
            manifestPlaceholders["cleartext"] = "true"
        }
    }

    buildFeatures {
        buildConfig = true
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}

dependencies {
    implementation("androidx.appcompat:appcompat:1.7.1")
    implementation("androidx.core:core-ktx:1.17.0")
    implementation("com.google.android.material:material:1.13.0")
    implementation("org.maplibre.gl:android-sdk-opengl:13.3.1")
}
