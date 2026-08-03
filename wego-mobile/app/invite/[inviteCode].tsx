import { useAuth } from "@/auth0/AuthContext";

import { joinGroup } from "@/apis/groupAPI";

import {
  router,

  useLocalSearchParams
} from "expo-router";

import {
  useEffect
} from "react";

import {
  ActivityIndicator,


  View
} from "react-native";
import { Alert } from '@/components/ui/app-alert';

import {
  saveInviteCode
} from "@/utils/deepLinkStorage";
import { useLanguage } from "@/contexts/LanguageContext";

export default function InvitePage() {
  const { t } = useLanguage();

  const { user } = useAuth();

  const { inviteCode }
    = useLocalSearchParams();

  useEffect(() => {

    const handleInvite = async () => {

      if (!inviteCode) {

        return;

      }

      // Chưa login

      if (!user) {

        await saveInviteCode(
          inviteCode as string
        );

        router.replace(
          "/login"
        );

        return;

      }

      try {

        await joinGroup(
          inviteCode as string
        );

        Alert.alert(
          t('success'),
          t('joinedGroup')
        );

        router.replace(
          "/(tabs)/groups"
        );

      }

      catch (error) {

        console.log(error);

        Alert.alert(
          t('error'),
          t('cannotJoinGroup')
        );

        router.replace(
          "/(tabs)/groups"
        );

      }

    };

    handleInvite();

  },

  [inviteCode, user, t]);

  return (

    <View

      style={{

        flex:1,

        justifyContent:"center",

        alignItems:"center"

      }}

    >

      <ActivityIndicator
        size="large"
      />

    </View>

  );

}
