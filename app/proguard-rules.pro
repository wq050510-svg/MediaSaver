# ProGuard / R8 rules for MediaSaver

# Chaquopy Python runtime & Kotlin-Python bridge callbacks
-keep class com.chaquo.python.** { *; }
-keepattributes *Annotation*, InnerClasses, Signature, EnclosingMethod
-keep @androidx.annotation.Keep class * { *; }
-keepclassmembers class * {
    @androidx.annotation.Keep *;
}
-keep interface com.personal.mediasaver.data.engine.PyProgressCallback { *; }
-keep interface com.personal.mediasaver.data.engine.PyCancelToken { *; }
-keep class * implements com.personal.mediasaver.data.engine.PyProgressCallback { *; }
-keep class * implements com.personal.mediasaver.data.engine.PyCancelToken { *; }

# kotlinx.serialization models & generated serializers
-keepattributes RuntimeVisibleAnnotations, AnnotationDefault
-keepclassmembers class kotlinx.serialization.json.** {
    *** Companion;
}
-keepclasseswithmembers class kotlinx.serialization.json.** {
    kotlinx.serialization.KSerializer serializer(...);
}
-keep,includedescriptorclasses class com.personal.mediasaver.domain.model.**$$serializer { *; }
-keepclassmembers class com.personal.mediasaver.domain.model.** {
    *** Companion;
}
-keepclasseswithmembers class com.personal.mediasaver.domain.model.** {
    kotlinx.serialization.KSerializer serializer(...);
}

# Room entities, DAOs, and database
-keep class * extends androidx.room.RoomDatabase { *; }
-keep class com.personal.mediasaver.data.local.** { *; }

-dontwarn org.slf4j.**
